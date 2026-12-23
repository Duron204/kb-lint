"""切块断裂类确定性规则（均为块级，``action="re-chunk"``）。

- ``KB-CHK-001`` 断表：块内出现 ≥ 1 行 pipe 表格行（``^\\s*\\|.*\\|\\s*$``，多行），
  但块内没有任何表格分隔行（``^\\s*\\|[\\s:|-]+\\|\\s*$``）→ major。
- ``KB-CHK-002`` 孤立标题：去掉首尾空白与非空行后，最后一行是 Markdown 标题行
  （``^#{1,6}\\s+\\S+``）——即整块只有标题、或标题落在块尾且后面没有正文 → minor。
- ``KB-CHK-003`` 大小异常：``len(text.strip()) < tiny_chunk_chars`` → minor；
  ``> huge_chunk_chars`` → major（issue 级严重度由规则函数按大小给出）。
- ``KB-CHK-004`` 截断：``text.strip()`` 以 ``，,、；;：:`` 之一结尾 → major。

规则函数均为纯函数：按输入顺序遍历 ``ctx.chunks``，不修改任何输入。
"""

from __future__ import annotations

import re

from kblint.models import Chunk, Issue, Severity
from kblint.rules.base import RuleContext, RuleSpec, make_issue

RULE_BROKEN_TABLE = "KB-CHK-001"
RULE_ORPHAN_HEADING = "KB-CHK-002"
RULE_CHUNK_SIZE = "KB-CHK-003"
RULE_TRUNCATED_END = "KB-CHK-004"

SUGGESTION_BROKEN_TABLE = "把切块上限调大或按标题/表格边界切分后重新入库"
SUGGESTION_ORPHAN_HEADING = "按标题边界切分，避免标题与正文分离"
SUGGESTION_CHUNK_SIZE = "调整切块大小后重新切块"
SUGGESTION_TRUNCATED_END = "按句子或段落边界切分，避免在句中截断"

_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$", re.MULTILINE)
_HEADING_RE = re.compile(r"^#{1,6}\s+\S+")
_TRUNCATED_ENDINGS = "，,、；;：:"

_SUMMARY_MAX_CHARS = 16


def _chunk_hint(chunk: Chunk) -> str:
    """中文位置提示：块序号（从 1 起）+ 空白折叠后的内容摘要。"""
    summary = " ".join(chunk.text.split())
    if len(summary) > _SUMMARY_MAX_CHARS:
        summary = summary[:_SUMMARY_MAX_CHARS] + "…"
    return f"第 {chunk.position + 1} 块「{summary}」"


def _is_heading_line(line: str) -> bool:
    return _HEADING_RE.match(line) is not None


def rule_broken_table(ctx: RuleContext) -> list[Issue]:
    """KB-CHK-001：块内有 pipe 表格行却缺少表格分隔行。"""
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        rows = _TABLE_ROW_RE.findall(chunk.text)
        if not rows or _TABLE_SEPARATOR_RE.search(chunk.text):
            continue
        issues.append(
            make_issue(
                ctx,
                RULE_BROKEN_TABLE,
                "chunking",
                Severity.MAJOR,
                f"{_chunk_hint(chunk)}中的表格被切断：包含表格行但缺少表头分隔行",
                chunk_ids=[chunk.id],
                suggestion=SUGGESTION_BROKEN_TABLE,
                action="re-chunk",
                evidence={"position": chunk.position, "table_rows": len(rows)},
            )
        )
    return issues


def rule_orphan_heading(ctx: RuleContext) -> list[Issue]:
    """KB-CHK-002：块的最后一行是 Markdown 标题（整块只有标题，或标题后无正文）。"""
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        lines = [line.strip() for line in chunk.text.splitlines() if line.strip()]
        if not lines or not _is_heading_line(lines[-1]):
            continue
        heading = lines[-1]
        if all(_is_heading_line(line) for line in lines):
            if len(lines) == 1:
                detail = f"只有标题「{heading}」，缺少正文"
            else:
                detail = f"只包含标题行，末行「{heading}」之后没有正文"
        else:
            detail = f"以孤立标题「{heading}」结尾，标题后缺少正文"
        issues.append(
            make_issue(
                ctx,
                RULE_ORPHAN_HEADING,
                "chunking",
                Severity.MINOR,
                f"{_chunk_hint(chunk)}{detail}",
                chunk_ids=[chunk.id],
                suggestion=SUGGESTION_ORPHAN_HEADING,
                action="re-chunk",
                evidence={"position": chunk.position, "heading": heading},
            )
        )
    return issues


def rule_chunk_size(ctx: RuleContext) -> list[Issue]:
    """KB-CHK-003：去空白后长度低于下限（minor）或超过上限（major）。"""
    tiny = ctx.options.tiny_chunk_chars
    huge = ctx.options.huge_chunk_chars
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        length = len(chunk.text.strip())
        if length < tiny:
            severity = Severity.MINOR
            threshold = tiny
            kind = "tiny"
            message = f"{_chunk_hint(chunk)}共 {length} 字，低于最小阈值 {tiny} 字，文本块过短"
        elif length > huge:
            severity = Severity.MAJOR
            threshold = huge
            kind = "huge"
            message = f"{_chunk_hint(chunk)}共 {length} 字，超过最大阈值 {huge} 字，文本块过长"
        else:
            continue
        issues.append(
            make_issue(
                ctx,
                RULE_CHUNK_SIZE,
                "chunking",
                severity,
                message,
                chunk_ids=[chunk.id],
                suggestion=SUGGESTION_CHUNK_SIZE,
                action="re-chunk",
                evidence={
                    "position": chunk.position,
                    "length": length,
                    "threshold": threshold,
                    "kind": kind,
                },
            )
        )
    return issues


def rule_truncated_ending(ctx: RuleContext) -> list[Issue]:
    """KB-CHK-004：去空白后以逗号、顿号、分号或冒号结尾，疑似句中截断。"""
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        stripped = chunk.text.strip()
        if not stripped or stripped[-1] not in _TRUNCATED_ENDINGS:
            continue
        ending = stripped[-1]
        issues.append(
            make_issue(
                ctx,
                RULE_TRUNCATED_END,
                "chunking",
                Severity.MAJOR,
                f"{_chunk_hint(chunk)}以「{ending}」结尾，疑似在句子中间被截断",
                chunk_ids=[chunk.id],
                suggestion=SUGGESTION_TRUNCATED_END,
                action="re-chunk",
                evidence={"position": chunk.position, "ending": ending},
            )
        )
    return issues


CHUNKING_RULES: list[RuleSpec] = [
    RuleSpec(RULE_BROKEN_TABLE, "chunking", Severity.MAJOR, rule_broken_table),
    RuleSpec(RULE_ORPHAN_HEADING, "chunking", Severity.MINOR, rule_orphan_heading),
    RuleSpec(RULE_CHUNK_SIZE, "chunking", Severity.MINOR, rule_chunk_size),
    RuleSpec(RULE_TRUNCATED_END, "chunking", Severity.MAJOR, rule_truncated_ending),
]
