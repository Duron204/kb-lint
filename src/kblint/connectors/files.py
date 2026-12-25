"""本地文件连接器：普通 Markdown/TXT 文档与 chunks.jsonl。

目录模式：
- 若目录顶层存在 `chunks.jsonl`，按 jsonl 模式读取（每行一块）；
- 否则递归扫描 `.md` / `.txt`（不跟随符号链接），默认跳过隐藏目录与
  `node_modules` / `.venv` / `venv` / `__pycache__` 等依赖目录，
  按 UTF-8（非法字节替换）读取，解析 frontmatter，并按类 Dify 规则切块。

也可直接传入一个 `.jsonl` 文件路径，等价于 jsonl 模式。
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

import yaml

from kblint.connectors.base import ConnectorError
from kblint.models import Chunk, Document

DEFAULT_PLAIN_AVAILABLE_FIELDS = ["document_id", "title", "source"]
REQUIRED_JSONL_FIELDS = ("id", "text", "document_id")
OPTIONAL_FIELDS = ("title", "source", "date", "version", "section", "page", "url")
LIFECYCLE_FIELDS = (
    "expires",
    "valid_until",
    "supersedes",
    "superseded_by",
    "status",
    "review_by",
    "effective",
)
DATE_ALIASES = ("updated", "updated_at", "created_at")
_DOC_METADATA_FIELDS = OPTIONAL_FIELDS + LIFECYCLE_FIELDS
_JSONL_KNOWN_FIELDS = frozenset(OPTIONAL_FIELDS)
_JSONL_RESERVED_KEYS = frozenset({"id", "text", "document_id", "position", *OPTIONAL_FIELDS, *DATE_ALIASES})
_STRINGIFY_FRONTMATTER_KEYS = frozenset({"date", "updated", "version"})
_PLAIN_SUFFIXES = frozenset({".md", ".txt"})
_SKIP_DIRNAMES = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__"})
MAX_PLAIN_FILE_BYTES = 10 * 1024 * 1024
_BINARY_SAMPLE_BYTES = 4096

_HEADING_RE = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)
_H1_RE = re.compile(r"^[ \t]{0,3}#[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)
_PARAGRAPH_BREAK_RE = re.compile(r"\r?\n[ \t]*\r?\n")
_SENTENCE_END = "。！？!?"
_SENTENCE_CLOSERS = "”’\"'）)]】」』》"


# ---------------------------------------------------------------------------
# frontmatter 解析
# ---------------------------------------------------------------------------


def _to_str_value(value: Any) -> str:
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, str):
        return value
    return str(value)


def _to_jsonable(value: Any) -> Any:
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(v) for v in value]
    return value


def _normalize_frontmatter_value(key: str, value: Any) -> Any:
    if value is None:
        return None
    if key in _STRINGIFY_FRONTMATTER_KEYS:
        return _to_str_value(value)
    return _to_jsonable(value)


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """解析文档开头的 YAML frontmatter，返回 `(metadata, body)`。

    - 无 frontmatter、frontmatter 非映射或 YAML 非法时返回 `({}, text)`，不抛异常；
    - `date` / `updated` / `version` 统一转为字符串（日期用 ISO 格式），其余日期值也转 ISO 字符串；
    - 正文 `body` 为闭合 `---` 之后的内容（不含 frontmatter）。
    """
    source = text.lstrip("\ufeff")
    lines = source.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, source
    closing = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            closing = i
            break
    if closing is None:
        return {}, source
    header = "".join(lines[1:closing])
    body = "".join(lines[closing + 1 :])
    try:
        loaded = yaml.safe_load(header)
    except yaml.YAMLError:
        return {}, source
    if loaded is None:
        loaded = {}
    if not isinstance(loaded, dict):
        return {}, source
    meta = {str(key): _normalize_frontmatter_value(str(key), value) for key, value in loaded.items()}
    return meta, body


# ---------------------------------------------------------------------------
# 类 Dify 切块器
# ---------------------------------------------------------------------------


def _trim_span(text: str, start: int, end: int) -> tuple[int, int] | None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if start >= end:
        return None
    return start, end


def _paragraph_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos = 0
    for match in _PARAGRAPH_BREAK_RE.finditer(text):
        trimmed = _trim_span(text, pos, match.start())
        if trimmed:
            spans.append(trimmed)
        pos = match.end()
    trimmed = _trim_span(text, pos, len(text))
    if trimmed:
        spans.append(trimmed)
    return spans


def _dot_ends_sentence(text: str, index: int, end: int) -> bool:
    """英文句点是否构成句末：后跟空白、行尾或非 ASCII 字符（如中文）才算。

    这样 ``3.5 元`` 的小数点、``www.example.com`` 的域名点与 ``v1.2`` 的版本点
    不会被当成分句位置；真正的 ``Done. Next`` 与 ``结束.下一句`` 仍会切开。
    """
    if index + 1 >= end:
        return True
    following = text[index + 1]
    if following.isspace():
        return True
    return ord(following) > 127


def _sentence_spans(text: str, start: int, end: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    seg_start = start
    i = start
    while i < end:
        ch = text[i]
        is_terminal = ch in _SENTENCE_END or (
            ch == "." and _dot_ends_sentence(text, i, end)
        )
        if is_terminal:
            j = i + 1
            while j < end and text[j] in _SENTENCE_CLOSERS:
                j += 1
            trimmed = _trim_span(text, seg_start, j)
            if trimmed:
                spans.append(trimmed)
            seg_start = j
            i = j
        elif ch == "\n":
            trimmed = _trim_span(text, seg_start, i)
            if trimmed:
                spans.append(trimmed)
            seg_start = i + 1
            i += 1
        else:
            i += 1
    trimmed = _trim_span(text, seg_start, end)
    if trimmed:
        spans.append(trimmed)
    return spans


def _hard_split(text: str, start: int, end: int, max_chars: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos = start
    while pos < end:
        nxt = min(pos + max_chars, end)
        trimmed = _trim_span(text, pos, nxt)
        if trimmed:
            spans.append(trimmed)
        pos = nxt
    return spans


def _build_segments(text: str, max_chars: int) -> list[tuple[int, int]]:
    segments: list[tuple[int, int]] = []
    for para_start, para_end in _paragraph_spans(text):
        if para_end - para_start <= max_chars:
            segments.append((para_start, para_end))
            continue
        for sent_start, sent_end in _sentence_spans(text, para_start, para_end):
            if sent_end - sent_start <= max_chars:
                segments.append((sent_start, sent_end))
            else:
                segments.extend(_hard_split(text, sent_start, sent_end, max_chars))
    return segments


def _split_with_offsets(text: str, max_chars: int = 500, overlap: int = 50) -> list[tuple[int, str]]:
    """切块并返回 `(块内新内容起始偏移, 块文本)`；块文本为原文切片。"""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap < 0:
        raise ValueError("overlap must be non-negative")
    overlap = min(overlap, max_chars - 1)
    segments = _build_segments(text, max_chars)
    if not segments:
        return []

    pieces: list[tuple[int, str]] = []
    seg_idx = 0
    prev_span: tuple[int, int] | None = None
    while seg_idx < len(segments):
        first_start, first_end = segments[seg_idx]
        if prev_span is None or overlap == 0:
            start = first_start
        else:
            prev_start, prev_end = prev_span
            usable_overlap = min(overlap, prev_end - prev_start)
            start = prev_end - usable_overlap
        end = first_end
        if end - start > max_chars:
            start = max(start, end - max_chars)
        last = seg_idx
        k = seg_idx + 1
        while k < len(segments) and segments[k][1] - start <= max_chars:
            end = segments[k][1]
            last = k
            k += 1
        pieces.append((first_start, text[start:end]))
        prev_span = (start, end)
        seg_idx = last + 1
    return pieces


def split_dify_like(text: str, max_chars: int = 500, overlap: int = 50) -> list[str]:
    """类 Dify 切块：按段落切，超长段落再按句切，块长 ≤ max_chars，相邻块尾部重叠 overlap 字符。"""
    return [piece for _, piece in _split_with_offsets(text, max_chars=max_chars, overlap=overlap)]


# ---------------------------------------------------------------------------
# 普通文档字段辅助
# ---------------------------------------------------------------------------


def _headings(text: str) -> list[tuple[int, str]]:
    result: list[tuple[int, str]] = []
    for match in _HEADING_RE.finditer(text):
        title = match.group(2).strip()
        if title:
            result.append((match.start(), title))
    return result


def _section_for_offset(headings: list[tuple[int, str]], offset: int) -> str | None:
    section: str | None = None
    for pos, title in headings:
        if pos > offset:
            break
        section = title
    return section


def _first_h1(text: str) -> str | None:
    match = _H1_RE.search(text)
    if not match:
        return None
    return match.group(1).strip() or None


def _resolve_title(meta: dict, body: str, file_path: Path) -> str | None:
    if "title" in meta:
        raw = meta["title"]
        if raw is None:
            return None
        text = raw.strip() if isinstance(raw, str) else str(raw).strip()
        return text or None
    h1 = _first_h1(body)
    if h1:
        return h1
    return file_path.stem or None


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return str(value)


def _optional_page(value: Any) -> int | str | None:
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value
    return str(value)


def _iter_plain_files(root: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not (current / name).is_symlink()
            and name not in _SKIP_DIRNAMES
            and not name.startswith(".")
        )
        for name in filenames:
            candidate = current / name
            if candidate.is_symlink() or not candidate.is_file():
                continue
            if candidate.suffix.lower() not in _PLAIN_SUFFIXES:
                continue
            rel = Path(os.path.relpath(candidate, root)).as_posix()
            found.append((rel, candidate))
    found.sort(key=lambda item: item[0])
    return found


# ---------------------------------------------------------------------------
# chunks.jsonl 解析
# ---------------------------------------------------------------------------


def _parse_position(value: Any, path: Path, lineno: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ConnectorError(f"{path} 第 {lineno} 行的 position 必须是整数")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError as exc:
            raise ConnectorError(f"{path} 第 {lineno} 行的 position 必须是整数") from exc
    raise ConnectorError(f"{path} 第 {lineno} 行的 position 必须是整数")


def _normalize_row_fields(row: dict) -> dict[str, Any]:
    """从 jsonl 行中提取可选字段（规范名），日期别名统一映射为 `date`。"""
    fields: dict[str, Any] = {}
    for name in OPTIONAL_FIELDS:
        if name == "date":
            continue
        if name in row and row[name] is not None:
            fields[name] = _optional_page(row[name]) if name == "page" else _optional_str(row[name])
    date_value = row.get("date")
    if date_value is None:
        for alias in DATE_ALIASES:
            if row.get(alias) is not None:
                date_value = row[alias]
                break
    if date_value is not None:
        fields["date"] = _optional_str(date_value)
    for key, value in row.items():
        if key in _JSONL_RESERVED_KEYS or value is None:
            continue
        fields[str(key)] = value
    return fields


def _looks_binary(sample: bytes) -> bool:
    """按 NUL 字节或高比例控制字符判断样本是否像二进制文件。"""
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    control = sum(
        1 for byte in sample if byte < 9 or 13 < byte < 32 or byte == 127
    )
    return control / len(sample) > 0.30


def load_chunks_jsonl(path: Path) -> list[Document]:
    """读取 chunks.jsonl：每行一块，按 `document_id` 分组，按 `position`（缺省按行序）排序。"""
    path = Path(path)
    try:
        content = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConnectorError(f"无法读取 chunks 文件：{path}：{exc}") from exc

    groups: dict[str, list[dict]] = {}
    doc_order: list[str] = []
    appeared_fields: set[str] = set()
    file_index = 0
    seen_ids: dict[str, int] = {}
    for lineno, raw_line in enumerate(content.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ConnectorError(f"{path} 第 {lineno} 行不是合法的 JSON：{exc.msg}") from exc
        if not isinstance(row, dict):
            raise ConnectorError(f"{path} 第 {lineno} 行必须是 JSON 对象")
        missing = [key for key in REQUIRED_JSONL_FIELDS if key not in row]
        if missing:
            raise ConnectorError(f"{path} 第 {lineno} 行缺少必需字段：{', '.join(missing)}")
        row_id, row_text, row_doc = row["id"], row["text"], row["document_id"]
        if not isinstance(row_id, str) or not row_id:
            raise ConnectorError(f"{path} 第 {lineno} 行的 id 必须是非空字符串")
        if row_id in seen_ids:
            raise ConnectorError(
                f"{path} 第 {lineno} 行的 id 重复：{row_id}（首次出现在第 {seen_ids[row_id]} 行）"
            )
        seen_ids[row_id] = lineno
        if not isinstance(row_doc, str) or not row_doc:
            raise ConnectorError(f"{path} 第 {lineno} 行的 document_id 必须是非空字符串")
        if not isinstance(row_text, str):
            raise ConnectorError(f"{path} 第 {lineno} 行的 text 必须是字符串")
        position = _parse_position(row.get("position"), path, lineno)
        fields = _normalize_row_fields(row)
        appeared_fields.update(name for name in fields if name in _JSONL_KNOWN_FIELDS)
        if row_doc not in groups:
            groups[row_doc] = []
            doc_order.append(row_doc)
        groups[row_doc].append(
            {
                "id": row_id,
                "text": row_text,
                "position": position,
                "fields": fields,
                "file_index": file_index,
            }
        )
        file_index += 1

    available_fields = ["document_id", "text"] + [name for name in OPTIONAL_FIELDS if name in appeared_fields]
    documents: list[Document] = []
    for doc_id in doc_order:
        rows = sorted(
            groups[doc_id],
            key=lambda entry: entry["position"] if entry["position"] is not None else entry["file_index"],
        )
        doc_meta: dict[str, Any] = {}
        doc_title: str | None = None
        for entry in rows:
            fields = entry["fields"]
            title = fields.get("title")
            if doc_title is None and isinstance(title, str) and title.strip():
                doc_title = title.strip()
            for name in _DOC_METADATA_FIELDS:
                if name == "title" or name in doc_meta or name not in fields:
                    continue
                value = fields[name]
                if isinstance(value, str) and not value.strip():
                    continue
                doc_meta[name] = value
            # 自定义字段（如 required_metadata 里的 department）也提升到文档元数据，
            # 让元数据规则能在文档级查到它们。
            for name, value in fields.items():
                if name in _DOC_METADATA_FIELDS or name in doc_meta:
                    continue
                if value is None or (isinstance(value, str) and not value.strip()):
                    continue
                doc_meta[name] = value
        if doc_title is not None:
            doc_meta["title"] = doc_title

        chunks: list[Chunk] = []
        for order_idx, entry in enumerate(rows):
            fields = entry["fields"]
            chunks.append(
                Chunk(
                    id=entry["id"],
                    document_id=doc_id,
                    text=entry["text"],
                    position=entry["position"] if entry["position"] is not None else order_idx,
                    title=fields.get("title"),
                    source=fields.get("source"),
                    section=fields.get("section"),
                    page=fields.get("page"),
                    url=fields.get("url"),
                    date=fields.get("date"),
                    version=fields.get("version"),
                    metadata=dict(fields),
                )
            )
        documents.append(
            Document(
                id=doc_id,
                title=doc_title,
                text="\n".join(entry["text"] for entry in rows),
                chunks=chunks,
                metadata=doc_meta,
                available_fields=list(available_fields),
            )
        )
    return documents


# ---------------------------------------------------------------------------
# 连接器
# ---------------------------------------------------------------------------


class FilesConnector:
    """本地文件连接器（目录或直接的 chunks.jsonl 文件）。"""

    def __init__(self, path: str | Path, chunk_max_chars: int = 500, chunk_overlap: int = 50) -> None:
        self.path = Path(path)
        self.chunk_max_chars = chunk_max_chars
        self.chunk_overlap = chunk_overlap
        self.label = f"files:{path}"

    def fetch(self) -> list[Document]:
        path = self.path
        if path.is_file():
            if path.suffix.lower() == ".jsonl":
                return load_chunks_jsonl(path)
            raise ConnectorError(f"不支持的源文件类型：{path}（仅支持 .jsonl 或目录）")
        if not path.is_dir():
            if path.suffix.lower() == ".jsonl":
                raise ConnectorError(f"chunks 文件不存在：{path}")
            raise ConnectorError(f"源路径不存在或不是目录：{path}")
        jsonl_path = path / "chunks.jsonl"
        if jsonl_path.is_file():
            return load_chunks_jsonl(jsonl_path)
        documents: list[Document] = []
        for rel, file_path in _iter_plain_files(path):
            document = self._load_plain_doc(rel, file_path)
            if document is not None:
                documents.append(document)
        return documents

    def _load_plain_doc(self, rel: str, file_path: Path) -> Document | None:
        try:
            size = file_path.stat().st_size
            if size == 0:
                raw = ""
            else:
                if size > MAX_PLAIN_FILE_BYTES:
                    return None
                data = file_path.read_bytes()
                if _looks_binary(data[:_BINARY_SAMPLE_BYTES]):
                    return None
                raw = (
                    data.decode("utf-8-sig", errors="replace")
                    .replace("\r\n", "\n")
                    .replace("\r", "\n")
                )
        except OSError:
            return None
        meta, body = parse_frontmatter(raw)
        title = _resolve_title(meta, body, file_path)
        metadata = dict(meta)
        metadata["title"] = title
        date_value = meta.get("date")
        if date_value in (None, ""):
            date_value = meta.get("updated")
        if date_value is not None:
            metadata["date"] = date_value
        version = _optional_str(meta.get("version"))
        source = _optional_str(meta.get("source"))
        url = _optional_str(meta.get("url"))
        page = _optional_page(meta.get("page"))

        headings = _headings(body)
        pieces = _split_with_offsets(body, max_chars=self.chunk_max_chars, overlap=self.chunk_overlap)
        chunks: list[Chunk] = []
        for i, (offset, piece_text) in enumerate(pieces):
            chunks.append(
                Chunk(
                    id=f"{rel}#{i}",
                    document_id=rel,
                    text=piece_text,
                    position=i,
                    title=title,
                    source=source,
                    section=_section_for_offset(headings, offset),
                    page=page,
                    url=url,
                    date=_optional_str(date_value),
                    version=version,
                    metadata=dict(metadata),
                )
            )
        return Document(
            id=rel,
            title=title,
            text=body,
            chunks=chunks,
            metadata=metadata,
            available_fields=list(DEFAULT_PLAIN_AVAILABLE_FIELDS),
        )
