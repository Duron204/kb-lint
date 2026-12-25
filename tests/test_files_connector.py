import itertools
import json
from pathlib import Path

import pytest
from helpers import make_doc

from kblint.config import RuleOptions, SourceConfig
from kblint.connectors import build_source
from kblint.connectors.base import ConnectorError, SourceConnector
from kblint.connectors.files import FilesConnector, parse_frontmatter, split_dify_like


def test_split_respects_max_chars_and_overlap():
    text = "。".join(f"第{i}条规定内容不少于十个字" for i in range(200))
    parts = split_dify_like(text, max_chars=500, overlap=50)
    assert len(parts) > 1 and all(len(p) <= 500 for p in parts)
    assert parts[1][:20] in parts[0]  # 重叠存在


def test_frontmatter_title_date_version():
    meta, body = parse_frontmatter("---\ntitle: 差旅制度\ndate: 2025-01-01\nversion: '2025'\n---\n正文")
    assert meta["title"] == "差旅制度" and meta["version"] == "2025" and body.strip() == "正文"


def test_plain_docs_connector_fields(tmp_path):
    (tmp_path / "差旅 制度.md").write_text("# 差旅制度\n\n住宿上限 800 元。\n", encoding="utf-8")
    (tmp_path / "ignore.png").write_bytes(b"\x89PNG")
    docs = FilesConnector(tmp_path).fetch()
    assert len(docs) == 1 and docs[0].id == "差旅 制度.md"
    assert docs[0].chunks[0].document_id == "差旅 制度.md"
    assert "document_id" in docs[0].available_fields and "title" in docs[0].available_fields


def test_chunks_jsonl_groups_and_builds_pseudo_document(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text(
        '{"id":"c1","text":"第一块","document_id":"d1","title":"手册","position":1}\n'
        '{"id":"c2","text":"第二块","document_id":"d1","position":2}\n',
        encoding="utf-8",
    )
    docs = FilesConnector(tmp_path).fetch()
    assert len(docs) == 1 and [c.id for c in docs[0].chunks] == ["c1", "c2"]
    assert docs[0].text == "第一块\n第二块" and docs[0].title == "手册"


def test_non_utf8_file_does_not_crash(tmp_path):
    (tmp_path / "gbk.md").write_bytes("差旅报销制度".encode("gbk"))
    docs = FilesConnector(tmp_path).fetch()
    assert len(docs) == 1 and "\ufffd" in docs[0].text


def test_symlink_loop_skipped(tmp_path):
    (tmp_path / "a.md").write_text("内容足够长的一段制度文本用于测试。", encoding="utf-8")
    try:
        (tmp_path / "loop").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        return
    assert len(FilesConnector(tmp_path).fetch()) == 1


# --- make_doc 辅助 ---


def test_make_doc_defaults():
    doc = make_doc("差旅制度-2024.md", ["第一块", "第二块"])
    assert doc.id == "差旅制度-2024.md" and doc.title == "差旅制度-2024"
    assert doc.text == "第一块\n第二块"
    assert [c.id for c in doc.chunks] == ["差旅制度-2024.md#0", "差旅制度-2024.md#1"]
    assert [c.document_id for c in doc.chunks] == ["差旅制度-2024.md"] * 2
    assert [c.position for c in doc.chunks] == [0, 1]
    assert all(c.title == "差旅制度-2024" for c in doc.chunks)
    assert doc.available_fields == ["document_id", "title", "source"]
    assert doc.metadata == {}


def test_make_doc_explicit_title_none_and_metadata_only_kw():
    doc = make_doc("d1.md", ["文本"], title=None, available_fields=["title"], expires="2025-12-31")
    assert doc.title is None and doc.chunks[0].title is None
    assert doc.available_fields == ["title"]
    assert doc.metadata == {"expires": "2025-12-31"}
    assert "source" not in doc.metadata


# --- split_dify_like ---


def test_split_empty_and_short_text():
    assert split_dify_like("") == []
    assert split_dify_like("  \n\n  ") == []
    assert split_dify_like("  短文本  ") == ["短文本"]


def test_split_prefers_paragraph_boundaries():
    text = "甲" * 60 + "\n\n" + "乙" * 60
    parts = split_dify_like(text, max_chars=100, overlap=0)
    assert parts == ["甲" * 60, "乙" * 60]


def test_split_overlong_paragraph_uses_sentence_boundaries():
    sentences = [f"第{i}条规则说明。" for i in range(30)]
    text = "".join(sentences)
    parts = split_dify_like(text, max_chars=100, overlap=0)
    assert len(parts) > 1 and all(len(p) <= 100 for p in parts)
    assert all(p.endswith("。") for p in parts[:-1])


def test_split_hard_splits_unbroken_text():
    text = "a" * 1000
    parts = split_dify_like(text, max_chars=120, overlap=0)
    assert all(len(p) <= 120 for p in parts)
    assert "".join(parts) == text


def test_split_overlap_is_exact_previous_tail():
    text = "\n\n".join(f"第{i}段内容足够长用于测试重叠逻辑。" for i in range(20))
    parts = split_dify_like(text, max_chars=100, overlap=20)
    assert len(parts) > 1
    for prev, cur in itertools.pairwise(parts):
        assert cur[:20] == prev[-20:]
        assert len(cur) <= 100


# --- parse_frontmatter ---


def test_frontmatter_normalizes_date_and_version_to_str():
    meta, body = parse_frontmatter(
        "---\ntitle: 制度\ndate: 2025-01-01\nupdated: 2025-02-01\nversion: 3\n---\n正文"
    )
    assert meta["date"] == "2025-01-01" and isinstance(meta["date"], str)
    assert meta["updated"] == "2025-02-01" and isinstance(meta["updated"], str)
    assert meta["version"] == "3" and isinstance(meta["version"], str)
    assert body == "正文"
    json.dumps(meta, ensure_ascii=False)


def test_frontmatter_absent_returns_empty_meta_and_original_text():
    text = "# 标题\n\n正文"
    meta, body = parse_frontmatter(text)
    assert meta == {} and body == text


def test_frontmatter_malformed_yaml_does_not_raise():
    text = "---\ntitle: [unclosed\n---\n正文"
    meta, body = parse_frontmatter(text)
    assert meta == {} and body == text


def test_frontmatter_non_mapping_and_unclosed_are_ignored():
    for text in ("---\n- a\n- b\n---\n正文", "---\ntitle: x\n正文"):
        meta, body = parse_frontmatter(text)
        assert meta == {} and body == text


def test_frontmatter_only_file_has_empty_body():
    meta, body = parse_frontmatter("---\ntitle: 只有头\n---")
    assert meta["title"] == "只有头" and body == ""


def test_frontmatter_empty_block():
    meta, body = parse_frontmatter("---\n---\n正文")
    assert meta == {} and body == "正文"


# --- 普通文档模式 ---


def test_plain_doc_frontmatter_metadata_and_chunk_slots(tmp_path):
    content = (
        "---\n"
        "title: 差旅制度\n"
        "date: 2025-01-01\n"
        "version: 2\n"
        "expires: 2026-01-01\n"
        "status: active\n"
        "source: 行政部\n"
        "---\n"
        "# 忽略的 H1\n\n住宿上限 800 元。"
    )
    (tmp_path / "doc.md").write_text(content, encoding="utf-8")
    [doc] = FilesConnector(tmp_path).fetch()
    assert doc.title == "差旅制度" and doc.metadata["title"] == "差旅制度"
    assert doc.metadata["date"] == "2025-01-01"
    assert doc.metadata["version"] == "2"
    assert doc.metadata["expires"] == "2026-01-01"
    assert doc.metadata["status"] == "active"
    json.dumps(doc.metadata, ensure_ascii=False)
    assert "差旅制度" not in doc.text  # 正文不含 frontmatter
    [chunk] = doc.chunks
    assert chunk.id == "doc.md#0" and chunk.title == "差旅制度"
    assert chunk.date == "2025-01-01" and chunk.version == "2" and chunk.source == "行政部"
    assert chunk.metadata["status"] == "active"
    assert chunk.text == "# 忽略的 H1\n\n住宿上限 800 元。"


def test_plain_doc_uses_updated_when_date_missing(tmp_path):
    (tmp_path / "doc.md").write_text("---\ntitle: 制度\nupdated: 2025-05-01\n---\n正文。", encoding="utf-8")
    [doc] = FilesConnector(tmp_path).fetch()
    assert doc.metadata["date"] == "2025-05-01"
    assert doc.chunks[0].date == "2025-05-01"


def test_plain_doc_blank_frontmatter_title_stays_none(tmp_path):
    (tmp_path / "doc.md").write_text("---\ntitle: '   '\n---\n# 不应回退的标题\n\n正文。", encoding="utf-8")
    [doc] = FilesConnector(tmp_path).fetch()
    assert doc.title is None
    assert doc.metadata["title"] is None
    assert doc.chunks[0].title is None


def test_plain_doc_title_falls_back_to_filename(tmp_path):
    (tmp_path / "报销说明.txt").write_text("没有标题键的纯文本。", encoding="utf-8")
    [doc] = FilesConnector(tmp_path).fetch()
    assert doc.title == "报销说明"
    assert doc.chunks[0].title == "报销说明"


def test_plain_doc_nested_ids_and_case_insensitive_suffixes(tmp_path):
    (tmp_path / "sub" / "dir").mkdir(parents=True)
    (tmp_path / "sub" / "dir" / "note.MD").write_text("# 笔记\n\n内容。", encoding="utf-8")
    (tmp_path / "top.TXT").write_text("顶层文本。", encoding="utf-8")
    (tmp_path / "skip.json").write_text("{}", encoding="utf-8")
    docs = FilesConnector(tmp_path).fetch()
    assert [d.id for d in docs] == ["sub/dir/note.MD", "top.TXT"]
    assert docs[0].chunks[0].id == "sub/dir/note.MD#0"
    assert docs[0].chunks[0].document_id == "sub/dir/note.MD"
    assert docs[0].title == "笔记" and docs[1].title == "top"


def test_plain_doc_sorted_order_and_empty_edge_cases(tmp_path):
    assert FilesConnector(tmp_path).fetch() == []
    (tmp_path / "b.md").write_text("乙。", encoding="utf-8")
    (tmp_path / "a.md").write_text("甲。", encoding="utf-8")
    (tmp_path / "empty.md").write_text("", encoding="utf-8")
    (tmp_path / "header_only.md").write_text("---\ntitle: 仅头\n---\n", encoding="utf-8")
    docs = FilesConnector(tmp_path).fetch()
    assert [d.id for d in docs] == ["a.md", "b.md", "empty.md", "header_only.md"]
    by_id = {d.id: d for d in docs}
    assert by_id["empty.md"].chunks == [] and by_id["empty.md"].text == ""
    assert by_id["header_only.md"].chunks == [] and by_id["header_only.md"].title == "仅头"


def test_plain_doc_sections_follow_nearest_heading(tmp_path):
    body = "# 总则\n\n总则内容第一段。\n\n## 差旅住宿\n\n住宿上限八百元。\n\n## 报销流程\n\n发票需要在七日内提交。"
    (tmp_path / "policy.md").write_text(body, encoding="utf-8")
    docs = FilesConnector(tmp_path, chunk_max_chars=40, chunk_overlap=0).fetch()
    [doc] = docs
    assert len(doc.chunks) >= 2
    assert all(len(c.text) <= 40 for c in doc.chunks)
    assert [c.id for c in doc.chunks] == [f"policy.md#{i}" for i in range(len(doc.chunks))]
    assert doc.chunks[0].section == "总则"
    assert doc.chunks[-1].section == "报销流程"
    assert all(c.section is not None for c in doc.chunks)


def test_plain_doc_respects_connector_chunk_options(tmp_path):
    (tmp_path / "long.md").write_text("。".join(f"第{i}条规定内容不少于十个字" for i in range(30)), encoding="utf-8")
    [doc] = FilesConnector(tmp_path, chunk_max_chars=60, chunk_overlap=10).fetch()
    assert len(doc.chunks) > 1
    assert all(len(c.text) <= 60 for c in doc.chunks)
    assert doc.chunks[1].text[:10] == doc.chunks[0].text[-10:]


def test_plain_doc_skips_symlinked_file(tmp_path):
    target = tmp_path / "real.md"
    target.write_text("真实内容。", encoding="utf-8")
    link = tmp_path / "link.md"
    try:
        link.symlink_to(target)
    except OSError:
        return
    assert [d.id for d in FilesConnector(tmp_path).fetch()] == ["real.md"]


# --- chunks.jsonl 模式 ---


def test_jsonl_position_ordering_overrides_file_order(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text(
        '{"id":"c3","text":"第三块","document_id":"d1","position":3}\n'
        "\n"
        '{"id":"c1","text":"第一块","document_id":"d1","position":1}\n'
        '{"id":"c2","text":"第二块","document_id":"d1","position":2}\n',
        encoding="utf-8",
    )
    [doc] = FilesConnector(tmp_path).fetch()
    assert [c.id for c in doc.chunks] == ["c1", "c2", "c3"]
    assert doc.text == "第一块\n第二块\n第三块"
    assert [c.position for c in doc.chunks] == [1, 2, 3]


def test_jsonl_without_position_uses_file_order(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text(
        '{"id":"a","text":"甲","document_id":"d"}\n{"id":"b","text":"乙","document_id":"d"}\n',
        encoding="utf-8",
    )
    [doc] = FilesConnector(tmp_path).fetch()
    assert [c.id for c in doc.chunks] == ["a", "b"]
    assert [c.position for c in doc.chunks] == [0, 1]


def test_jsonl_direct_file_path(tmp_path):
    p = tmp_path / "export.jsonl"
    p.write_text('{"id":"c1","text":"内容","document_id":"d9"}\n', encoding="utf-8")
    docs = FilesConnector(p).fetch()
    assert len(docs) == 1 and docs[0].id == "d9"


def test_jsonl_directory_takes_precedence_over_plain_docs(tmp_path):
    (tmp_path / "chunks.jsonl").write_text('{"id":"c1","text":"块","document_id":"d1"}\n', encoding="utf-8")
    (tmp_path / "a.md").write_text("# 甲\n\n正文。", encoding="utf-8")
    docs = FilesConnector(tmp_path).fetch()
    assert [d.id for d in docs] == ["d1"]


def test_jsonl_optional_fields_metadata_and_available_fields(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text(
        json.dumps(
            {
                "id": "c1",
                "text": "第一块",
                "document_id": "d1",
                "title": "手册",
                "updated_at": "2025-03-01",
                "page": 2,
                "url": "https://example.test/1",
                "source": "官网",
                "version": "v1",
                "section": "第一章",
                "custom": "ignored-by-fields",
            },
            ensure_ascii=False,
        )
        + "\n"
        + '{"id":"c2","text":"第二块","document_id":"d1","date":"2025-04-01","updated":"2025-05-01"}\n',
        encoding="utf-8",
    )
    [doc] = FilesConnector(tmp_path).fetch()
    assert doc.title == "手册"
    assert doc.available_fields == ["document_id", "text", "title", "source", "date", "version", "section", "page", "url"]
    assert doc.metadata["title"] == "手册"
    assert doc.metadata["date"] == "2025-03-01"
    assert doc.metadata["version"] == "v1" and doc.metadata["url"] == "https://example.test/1"
    assert doc.metadata["page"] == 2 and doc.metadata["section"] == "第一章"
    c1, c2 = doc.chunks
    assert c1.date == "2025-03-01" and c1.page == 2 and c1.section == "第一章"
    assert c1.source == "官网" and c1.version == "v1" and c1.url == "https://example.test/1"
    assert c1.title == "手册" and c1.metadata["title"] == "手册"
    assert c1.metadata["custom"] == "ignored-by-fields"
    assert "updated_at" not in c1.metadata
    assert c2.date == "2025-04-01"  # 显式 date 优先于 updated 别名
    assert "date" in doc.metadata


def test_jsonl_date_aliases_count_as_date(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text(
        '{"id":"c1","text":"甲","document_id":"d1","updated":"2025-01-02"}\n'
        '{"id":"c2","text":"乙","document_id":"d1","created_at":"2025-01-03"}\n',
        encoding="utf-8",
    )
    [doc] = FilesConnector(tmp_path).fetch()
    assert "date" in doc.available_fields and "updated" not in doc.available_fields
    assert doc.chunks[0].date == "2025-01-02" and doc.chunks[1].date == "2025-01-03"


def test_jsonl_lifecycle_keys_stay_out_of_available_fields(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text(
        '{"id":"c1","text":"甲","document_id":"d1","title":"手册","status":"draft","expires":"2026-01-01"}\n'
        '{"id":"c2","text":"乙","document_id":"d1","valid_until":"2026-06-01","superseded_by":"d2","custom":"x"}\n',
        encoding="utf-8",
    )
    [doc] = FilesConnector(tmp_path).fetch()
    assert doc.available_fields == ["document_id", "text", "title"]
    assert "status" not in doc.available_fields and "expires" not in doc.available_fields
    assert "valid_until" not in doc.available_fields and "superseded_by" not in doc.available_fields
    assert "custom" not in doc.available_fields
    assert doc.metadata["status"] == "draft" and doc.metadata["expires"] == "2026-01-01"
    assert doc.metadata["valid_until"] == "2026-06-01" and doc.metadata["superseded_by"] == "d2"
    assert doc.chunks[0].metadata["status"] == "draft"
    assert doc.chunks[1].metadata["valid_until"] == "2026-06-01"


def test_jsonl_groups_multiple_documents_in_first_seen_order(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text(
        '{"id":"b1","text":"乙一","document_id":"b"}\n'
        '{"id":"a1","text":"甲一","document_id":"a","title":"甲文档"}\n'
        '{"id":"b2","text":"乙二","document_id":"b"}\n',
        encoding="utf-8",
    )
    docs = FilesConnector(tmp_path).fetch()
    assert [d.id for d in docs] == ["b", "a"]
    assert [c.id for c in docs[0].chunks] == ["b1", "b2"]
    assert docs[0].title is None and "title" not in docs[0].metadata
    assert docs[1].title == "甲文档"
    assert docs[0].available_fields == ["document_id", "text", "title"]
    assert docs[1].available_fields == ["document_id", "text", "title"]


@pytest.mark.parametrize(
    ("content", "match"),
    [
        ('{"id":"c1","text":"缺少 document_id"}\n', "缺少必需字段"),
        ('{"id":"c1","document_id":"d"}\n', "缺少必需字段"),
        ('{"id":"c1","text":"缺 id","document_id":"d"\n', "不是合法的 JSON"),
        ('["not","an","object"]\n', "JSON 对象"),
        ('{"id":"","text":"x","document_id":"d"}\n', "id"),
        ('{"id":"c1","text":123,"document_id":"d"}\n', "text"),
    ],
)
def test_jsonl_malformed_lines_raise_connector_error(tmp_path, content, match):
    p = tmp_path / "chunks.jsonl"
    p.write_text(content, encoding="utf-8")
    with pytest.raises(ConnectorError, match=match):
        FilesConnector(tmp_path).fetch()


def test_jsonl_error_message_has_line_number_and_file(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text('{"id":"c1","text":"ok","document_id":"d"}\nnot json\n', encoding="utf-8")
    with pytest.raises(ConnectorError) as excinfo:
        FilesConnector(tmp_path).fetch()
    message = str(excinfo.value)
    assert "第 2 行" in message and "chunks.jsonl" in message


def test_empty_jsonl_returns_empty_list(tmp_path):
    (tmp_path / "chunks.jsonl").write_text("\n  \n", encoding="utf-8")
    assert FilesConnector(tmp_path).fetch() == []


def test_plain_scan_skips_hidden_and_dependency_directories(tmp_path):
    (tmp_path / "guide.md").write_text("# 指南\n\n正文内容。", encoding="utf-8")
    for skipped in (
        ".git",
        ".venv",
        ".hidden",
        "node_modules",
        "venv",
        "__pycache__",
        "web/node_modules",
    ):
        directory = tmp_path / skipped
        directory.mkdir(parents=True)
        (directory / "noise.md").write_text("# 噪声\n\n不应被扫描。", encoding="utf-8")
    nested = tmp_path / "docs"
    nested.mkdir()
    (nested / "ok.md").write_text("# 文档\n\n正常内容。", encoding="utf-8")

    docs = FilesConnector(tmp_path).fetch()
    assert [doc.id for doc in docs] == ["docs/ok.md", "guide.md"]


def test_missing_jsonl_path_reports_chunks_file_message(tmp_path):
    missing = tmp_path / "missing.jsonl"
    with pytest.raises(ConnectorError) as excinfo:
        FilesConnector(missing).fetch()
    message = str(excinfo.value)
    assert "chunks 文件不存在" in message
    assert "missing.jsonl" in message


def test_missing_directory_path_keeps_existing_message(tmp_path):
    missing = tmp_path / "no-such-dir"
    with pytest.raises(ConnectorError, match="源路径不存在或不是目录"):
        FilesConnector(missing).fetch()


# --- build_source 与协议 ---


def test_build_source_files_returns_files_connector(tmp_path):
    source = SourceConfig(type="files", path=str(tmp_path))
    options = RuleOptions(chunk_max_chars=123, chunk_overlap=7)
    connector = build_source(source, options)
    assert isinstance(connector, FilesConnector)
    assert isinstance(connector, SourceConnector)
    assert connector.path == Path(tmp_path)
    assert connector.chunk_max_chars == 123 and connector.chunk_overlap == 7
    assert connector.label == f"files:{tmp_path}"
    assert connector.fetch() == []


def test_build_source_accepts_api_key_and_rejects_unsupported_types(tmp_path):
    connector = build_source(SourceConfig(type="files", path=str(tmp_path)), RuleOptions(), api_key="secret")
    assert isinstance(connector, FilesConnector)
    for source_type in ("unknown",):
        with pytest.raises(ConnectorError, match=f"不支持的 source.type：{source_type}"):
            build_source(SourceConfig(type=source_type), RuleOptions())


def test_files_connector_label_uses_given_path(tmp_path):
    connector = FilesConnector(tmp_path)
    assert connector.label == f"files:{tmp_path}"
    assert FilesConnector(str(tmp_path)).label == f"files:{tmp_path}"


def test_files_connector_missing_path_raises_connector_error(tmp_path):
    with pytest.raises(ConnectorError):
        FilesConnector(tmp_path / "does-not-exist").fetch()


def test_plain_doc_with_bom_keeps_h1_title_and_strips_bom(tmp_path):
    (tmp_path / "bom.md").write_bytes(
        b"\xef\xbb\xbf# BOM \xe6\xa0\x87\xe9\xa2\x98\n\n\xe6\xad\xa3\xe6\x96\x87\xe5\x86\x85\xe5\xae\xb9\xe3\x80\x82"
    )
    [doc] = FilesConnector(tmp_path).fetch()
    assert doc.title == "BOM 标题"
    assert doc.chunks[0].text.startswith("# BOM 标题")
    assert not doc.chunks[0].text.startswith("﻿")


def test_plain_doc_skips_binary_and_oversized_files(tmp_path, monkeypatch):
    import kblint.connectors.files as files_module

    (tmp_path / "good.md").write_text("# 正常\n\n正文内容。", encoding="utf-8")
    (tmp_path / "bin.md").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00IHDR" + b"\x00" * 64)
    (tmp_path / "huge.md").write_text("长" * 100, encoding="utf-8")
    monkeypatch.setattr(files_module, "MAX_PLAIN_FILE_BYTES", 50)
    docs = FilesConnector(tmp_path).fetch()
    assert [doc.id for doc in docs] == ["good.md"]


def test_jsonl_duplicate_chunk_id_raises_connector_error(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text(
        '{"id":"c1","text":"甲","document_id":"d1"}\n'
        '{"id":"c1","text":"乙","document_id":"d2"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ConnectorError) as excinfo:
        FilesConnector(tmp_path).fetch()
    message = str(excinfo.value)
    assert "第 2 行" in message and "重复" in message and "c1" in message


def test_jsonl_custom_fields_become_document_metadata(tmp_path):
    p = tmp_path / "chunks.jsonl"
    p.write_text(
        '{"id":"c1","text":"甲","document_id":"d1","department":"财务部","position":1}\n'
        '{"id":"c2","text":"乙","document_id":"d1","position":2}\n',
        encoding="utf-8",
    )
    [doc] = FilesConnector(tmp_path).fetch()
    assert doc.metadata["department"] == "财务部"
    assert doc.chunks[0].metadata["department"] == "财务部"
    assert "department" not in doc.available_fields
