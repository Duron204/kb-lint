from datetime import date

from helpers import make_doc

from kblint.config import KblintConfig, RuleOptions
from kblint.models import Severity
from kblint.rules import ALL_RULES, run_deterministic_rules
from kblint.rules.chunking import CHUNKING_RULES

NOW = date(2026, 12, 22)

CLEAN_TEXT = (
    "员工因公出差产生的城市间交通费、住宿费和伙食补助费，"
    "按照公司差旅费管理办法规定的标准据实报销，超标准部分由个人自行承担。"
)


def run(docs, **cfg_kw):
    cfg = KblintConfig(**cfg_kw)
    return run_deterministic_rules(docs, RuleOptions(), cfg, NOW)


def chunk_issues(docs, rule_id=None, **cfg_kw):
    issues = [i for i in run(docs, **cfg_kw) if i.category == "chunking"]
    if rule_id is not None:
        issues = [i for i in issues if i.rule_id == rule_id]
    return issues


def issues_for(docs, rule_id, **cfg_kw):
    return chunk_issues(docs, rule_id, **cfg_kw)


def test_broken_table():
    broken = "| 城市 | 上限 |\n| 一线 | 800 |"
    issues = issues_for([make_doc("table.md", [broken])], "KB-CHK-001")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.category == "chunking"
    assert issue.severity is Severity.MAJOR
    assert issue.action == "re-chunk"
    assert issue.chunk_ids == ["table.md#0"]
    assert "表格" in issue.message
    assert "第 1 块" in issue.message
    assert issue.suggestion == "把切块上限调大或按标题/表格边界切分后重新入库"
    assert issue.evidence["table_rows"] == 2

    complete = "| 城市 | 上限 |\n|---|---|\n| 一线 | 800 |"
    assert issues_for([make_doc("ok.md", [complete])], "KB-CHK-001") == []


def test_orphan_heading():
    issues = issues_for([make_doc("h.md", ["## 报销标准"])], "KB-CHK-002")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.category == "chunking"
    assert issue.severity is Severity.MINOR
    assert issue.action == "re-chunk"
    assert issue.chunk_ids == ["h.md#0"]
    assert "标题" in issue.message
    assert "报销标准" in issue.message
    assert issue.suggestion == "按标题边界切分，避免标题与正文分离"


def test_chunk_size():
    tiny_issues = issues_for([make_doc("tiny.md", ["太短了"])], "KB-CHK-003")
    assert len(tiny_issues) == 1
    tiny = tiny_issues[0]
    assert tiny.category == "chunking"
    assert tiny.severity is Severity.MINOR
    assert tiny.action == "re-chunk"
    assert "过短" in tiny.message and "30" in tiny.message
    assert tiny.suggestion == "调整切块大小后重新切块"

    huge_issues = issues_for([make_doc("huge.md", ["长" * 1600])], "KB-CHK-003")
    assert len(huge_issues) == 1
    huge = huge_issues[0]
    assert huge.category == "chunking"
    assert huge.severity is Severity.MAJOR
    assert huge.action == "re-chunk"
    assert "过长" in huge.message and "1500" in huge.message


def test_truncated_ending():
    issues = issues_for([make_doc("cut.md", ["住宿标准如下，"])], "KB-CHK-004")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.category == "chunking"
    assert issue.severity is Severity.MAJOR
    assert issue.action == "re-chunk"
    assert issue.suggestion == "按句子或段落边界切分，避免在句中截断"
    assert issues_for([make_doc("ok.md", ["住宿标准如下。"])], "KB-CHK-004") == []


def test_clean_chunk_no_issue():
    assert 30 <= len(CLEAN_TEXT) <= 1500
    assert CLEAN_TEXT.endswith("。")
    assert chunk_issues([make_doc("clean.md", [CLEAN_TEXT])]) == []


def test_heading_followed_by_body_not_orphaned():
    text = "## 报销标准\n一线城市住宿上限为每晚八百元，凭发票报销，超标部分自理。"
    assert len(text) >= 30
    assert issues_for([make_doc("h.md", [text])], "KB-CHK-002") == []


def test_heading_at_chunk_tail_is_orphaned():
    doc = make_doc("tail.md", ["上一节正文介绍报销范围，具体标准参见下一节内容。\n## 下一节"])
    issues = issues_for([doc], "KB-CHK-002")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.chunk_ids == ["tail.md#0"]
    assert "下一节" in issue.message
    assert issue.evidence["heading"] == "## 下一节"

    doc_blank = make_doc("blank.md", ["上一节正文介绍报销范围，具体标准参见下一节内容。\n### 下一节\n\n  "])
    assert len(issues_for([doc_blank], "KB-CHK-002")) == 1


def test_heading_edge_cases():
    multi = "# 第一章\n## 第一节"
    assert len(issues_for([make_doc("m.md", [multi])], "KB-CHK-002")) == 1
    not_heading = "正文段落说明如下内容。\n####### 七个井号不是标题"
    assert issues_for([make_doc("n.md", [not_heading])], "KB-CHK-002") == []
    inline_heading = "一段说明文字提及 # 标签 但最后一行仍是正文。"
    assert issues_for([make_doc("i.md", [inline_heading])], "KB-CHK-002") == []


def test_separator_row_prevents_broken_table():
    aligned = "| 城市 | 上限 |\n| :--- | ---: |\n| 一线 | 800 |"
    assert issues_for([make_doc("ok.md", [aligned])], "KB-CHK-001") == []


def test_table_without_edge_pipes_not_flagged():
    no_edges = "城市 | 上限\n一线 | 800"
    assert issues_for([make_doc("a.md", [no_edges])], "KB-CHK-001") == []
    one_edge = "| 城市 | 上限\n一线 | 800"
    assert issues_for([make_doc("b.md", [one_edge])], "KB-CHK-001") == []


def test_table_row_anywhere_in_chunk_is_flagged():
    text = "报销标准如下：\n| 城市 | 上限 |\n| 一线 | 800 |"
    issues = issues_for([make_doc("t.md", [text])], "KB-CHK-001")
    assert len(issues) == 1
    assert issues[0].chunk_ids == ["t.md#0"]


def test_chunk_size_threshold_boundaries():
    tiny = RuleOptions().tiny_chunk_chars
    huge = RuleOptions().huge_chunk_chars
    doc = make_doc(
        "b.md",
        [
            "   " + "甲" * tiny + "  \n",
            "乙" * (tiny - 1),
            "丙" * huge,
            "丁" * (huge + 1),
        ],
    )
    issues = issues_for([doc], "KB-CHK-003")
    assert [(i.chunk_ids, i.severity) for i in issues] == [
        (["b.md#1"], Severity.MINOR),
        (["b.md#3"], Severity.MAJOR),
    ]
    assert issues[0].evidence["length"] == tiny - 1
    assert issues[1].evidence["length"] == huge + 1


def test_chunk_size_respects_options():
    doc = make_doc("c.md", ["甲" * 50])
    options = RuleOptions(chunk_max_chars=100, tiny_chunk_chars=60, huge_chunk_chars=100)
    issues = run_deterministic_rules([doc], options, KblintConfig(), NOW)
    chk3 = [i for i in issues if i.rule_id == "KB-CHK-003"]
    assert len(chk3) == 1
    assert chk3[0].severity is Severity.MINOR
    assert "60" in chk3[0].message


def test_truncated_ending_punctuation_variants():
    for ending in ("，", ",", "、", "；", ";", "：", ":"):
        issues = issues_for([make_doc("t.md", [f"住宿标准如下{ending}"])], "KB-CHK-004")
        assert len(issues) == 1, ending
        assert issues[0].evidence["ending"] == ending
    trailing_space = issues_for([make_doc("s.md", ["住宿标准如下，  \n"])], "KB-CHK-004")
    assert len(trailing_space) == 1

    for ending in ("。", "！", "？", ".", "!", "?", "）", "」", "…"):
        issues = issues_for([make_doc("ok.md", [f"住宿标准如下{ending}"])], "KB-CHK-004")
        assert issues == [], ending


def test_disable_and_severity_override():
    docs = [make_doc("a.md", ["太短了"])]
    off = run(docs, disable=["KB-CHK-003"])
    assert not any(i.rule_id == "KB-CHK-003" for i in off)
    assert [i for i in off if i.category == "chunking"] == []

    over = run(docs, severity={"KB-CHK-003": "critical"})
    chk3 = [i for i in over if i.rule_id == "KB-CHK-003"]
    assert chk3 and all(i.severity is Severity.CRITICAL for i in chk3)

    huge = run([make_doc("h.md", ["长" * 1600])], severity={"KB-CHK-003": "minor"})
    chk3_huge = [i for i in huge if i.rule_id == "KB-CHK-003"]
    assert chk3_huge and all(i.severity is Severity.MINOR for i in chk3_huge)


def test_chunk_ids_and_document_fields_auto_filled():
    doc = make_doc("policy/travel.md", ["上一节正文介绍报销范围，具体标准参见下一节内容。\n## 下一节"], title="差旅制度")
    issues = issues_for([doc], "KB-CHK-002")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.chunk_ids == ["policy/travel.md#0"]
    assert issue.document_id == "policy/travel.md"
    assert issue.document_title == "差旅制度"
    assert "第 1 块" in issue.message


def test_chunks_processed_in_order_and_multiple_rules_can_fire():
    doc = make_doc(
        "multi.md",
        ["## 报销标准", "太短了", "上一节正文介绍报销范围，具体标准参见下一节内容。\n## 下一节"],
    )
    orphan = issues_for([doc], "KB-CHK-002")
    assert [i.chunk_ids for i in orphan] == [["multi.md#0"], ["multi.md#2"]]
    tiny = issues_for([doc], "KB-CHK-003")
    assert [i.chunk_ids for i in tiny] == [["multi.md#0"], ["multi.md#1"]]
    assert issues_for([doc], "KB-CHK-004") == []
    assert issues_for([doc], "KB-CHK-001") == []
    assert {i.rule_id for i in chunk_issues([doc])} == {"KB-CHK-002", "KB-CHK-003"}
    assert "第 3 块" in orphan[1].message


def test_rules_do_not_mutate_inputs():
    text = "| 城市 | 上限 |\n| 一线 | 800 |"
    doc = make_doc("raw.md", [text])
    before = doc.model_dump()
    run([doc])
    assert doc.model_dump() == before


def test_chunker_output_semicolon_decimal_and_url_do_not_trigger_truncation():
    from kblint.connectors.files import split_dify_like

    sentence_a = "价格 3.5 元请见 www.a.cn。"
    sentence_b = "规则一；规则二续写内容。"
    assert len(sentence_a) <= 22 and len(sentence_b) <= 22
    text = sentence_a + sentence_b
    parts = split_dify_like(text, max_chars=22, overlap=0)
    assert parts == [sentence_a, sentence_b]
    assert any("3.5" in part and "www.a.cn" in part for part in parts)
    doc = make_doc("split.md", parts, available_fields=[])
    assert issues_for([doc], "KB-CHK-004") == []

    semicolon_text = "说明一；说明二；说明三。说明四；说明五；说明六。"
    parts_two = split_dify_like(semicolon_text, max_chars=20, overlap=0)
    assert parts_two == ["说明一；说明二；说明三。", "说明四；说明五；说明六。"]
    doc_two = make_doc("semi.md", parts_two, available_fields=[])
    assert issues_for([doc_two], "KB-CHK-004") == []


def test_chunking_rules_registered_in_order():
    assert [spec.rule_id for spec in CHUNKING_RULES] == [
        "KB-CHK-001",
        "KB-CHK-002",
        "KB-CHK-003",
        "KB-CHK-004",
    ]
    assert [spec.default_severity for spec in CHUNKING_RULES] == [
        Severity.MAJOR,
        Severity.MINOR,
        Severity.MINOR,
        Severity.MAJOR,
    ]
    assert all(spec.category == "chunking" for spec in CHUNKING_RULES)
    assert [spec.rule_id for spec in ALL_RULES if spec.category == "chunking"] == [
        "KB-CHK-001",
        "KB-CHK-002",
        "KB-CHK-003",
        "KB-CHK-004",
    ]
