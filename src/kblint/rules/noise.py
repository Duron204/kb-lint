"""噪声类确定性规则（均为块级，``action="re-ingest"``）。

- ``KB-NOI-001`` 乱码字符：U+FFFD、私用区（U+E000–U+F8FF、U+F0000–U+FFFFD）与
  C0/C1 控制字符（不含 ``\\n``、``\\r``、``\\t``）占比 ≥ ``garbage_ratio_minor``
  → minor，≥ ``garbage_ratio_major`` → major（issue 级严重度由规则函数给出）。
- ``KB-NOI-002`` mojibake：UTF-8 文本被按 Latin-1 / CP1252 误解码产生的“字符对”
  （如 ``Ã©``、``æ˜¯``、``â€™``）占比 ≥ 0.005 → major。
- ``KB-NOI-003`` 重复页眉页脚 / 样板行（文档级）：归一化后长度 ≥ 10 的行在
  ≥ ``max(boilerplate_min_docs, ceil(boilerplate_doc_ratio * 文档总数))`` 篇
  不同文档中出现时，对每篇含该行的文档各报一条 → minor。
- ``KB-NOI-004`` 全半角混杂：同一块内全角标点（，。；：！？）与半角标点
  （,.;:!?）占总字符数的比例都 ≥ 0.05 → minor。

规则函数均为纯函数：按输入顺序遍历 ``ctx.chunks`` / ``ctx.documents``，不修改任何输入。
"""

from __future__ import annotations

import math
import re

from kblint.models import Issue, Severity
from kblint.rules.base import RuleContext, RuleSpec, make_issue
from kblint.textutil import normalize_text

RULE_GARBAGE_CHARS = "KB-NOI-001"
RULE_MOJIBAKE = "KB-NOI-002"
RULE_BOILERPLATE = "KB-NOI-003"
RULE_MIXED_WIDTH_PUNCTUATION = "KB-NOI-004"

MOJIBAKE_MIN_RATIO = 0.005
BOILERPLATE_MIN_LINE_CHARS = 10
BOILERPLATE_LINE_MAX_CHARS = 40
MIXED_WIDTH_MIN_RATIO = 0.05

FULLWIDTH_PUNCTUATION = "，。；：！？"
HALFWIDTH_PUNCTUATION = ",.;:!?"

_MOJIBAKE_LEAD_CHARS = "ÃÂâðæäåçéèïîôöûùüñ"
_MOJIBAKE_CP1252_CHARS = (
    "ŒœŠšŸŽžƒˆ˜"
    "–—‘’‚“”„†‡"
    "•…‰‹›€™"
)
_MOJIBAKE_RE = re.compile(
    f"[{re.escape(_MOJIBAKE_LEAD_CHARS)}]"
    f"[\\x80-\\xbf{re.escape(_MOJIBAKE_CP1252_CHARS)}]"
)

SUGGESTION_GARBAGE_CHARS = "疑似 PDF 抽取或编码损坏，建议修正源文件后重新入库"
SUGGESTION_MOJIBAKE = "疑似 UTF-8 文本被按 Latin-1 / CP1252 误解码，建议以正确编码重新读取源文件后入库"
SUGGESTION_BOILERPLATE = "清理页眉页脚/水印等样板内容后重新入库"
SUGGESTION_MIXED_WIDTH = "统一标点用法：中文正文使用全角标点，或按规范统一为半角后重新入库"


def _is_garbage_char(char: str) -> bool:
    """U+FFFD、私用区与 C0/C1 控制字符（排除换行、回车、制表符）。"""
    if char in "\n\r\t":
        return False
    code = ord(char)
    return (
        code == 0xFFFD
        or 0xE000 <= code <= 0xF8FF
        or 0xF0000 <= code <= 0xFFFFD
        or 0x00 <= code <= 0x1F
        or 0x7F <= code <= 0x9F
    )


def rule_garbage_chars(ctx: RuleContext) -> list[Issue]:
    """KB-NOI-001：乱码 / 控制字符占比过高。"""
    minor_threshold = ctx.options.garbage_ratio_minor
    major_threshold = ctx.options.garbage_ratio_major
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        text = chunk.text
        if not text:
            continue
        count = sum(_is_garbage_char(char) for char in text)
        ratio = count / len(text)
        if ratio < minor_threshold:
            continue
        severity = Severity.MAJOR if ratio >= major_threshold else Severity.MINOR
        issues.append(
            make_issue(
                ctx,
                RULE_GARBAGE_CHARS,
                "noise",
                severity,
                f"文本块包含 {count} 个乱码或控制字符（占比 {ratio:.2%}），乱码字符占比过高",
                chunk_ids=[chunk.id],
                suggestion=SUGGESTION_GARBAGE_CHARS,
                action="re-ingest",
                evidence={"ratio": round(ratio, 4), "count": count},
            )
        )
    return issues


def rule_mojibake(ctx: RuleContext) -> list[Issue]:
    """KB-NOI-002：UTF-8 被误解码产生的 mojibake 字符对占比 ≥ 0.005。"""
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        text = chunk.text
        if not text:
            continue
        matches = len(_MOJIBAKE_RE.findall(text))
        if not matches:
            continue
        ratio = (matches * 2) / len(text)
        if ratio < MOJIBAKE_MIN_RATIO:
            continue
        issues.append(
            make_issue(
                ctx,
                RULE_MOJIBAKE,
                "noise",
                Severity.MAJOR,
                f"文本块疑似 UTF-8 误解码产生的乱码（命中 {matches} 处，占比 {ratio:.2%}）",
                chunk_ids=[chunk.id],
                suggestion=SUGGESTION_MOJIBAKE,
                action="re-ingest",
                evidence={"ratio": round(ratio, 4), "matches": matches},
            )
        )
    return issues


def rule_boilerplate_lines(ctx: RuleContext) -> list[Issue]:
    """KB-NOI-003：跨文档重复出现的页眉 / 页脚 / 样板行，每篇含该行的文档一条。"""
    total_docs = len(ctx.documents)
    threshold = max(
        ctx.options.boilerplate_min_docs,
        math.ceil(ctx.options.boilerplate_doc_ratio * total_docs),
    )
    per_doc_lines: list[dict[str, str]] = []
    doc_counts: dict[str, int] = {}
    for doc in ctx.documents:
        seen: dict[str, str] = {}
        for raw_line in doc.text.splitlines():
            normalized = normalize_text(raw_line)
            if len(normalized) < BOILERPLATE_MIN_LINE_CHARS or normalized in seen:
                continue
            seen[normalized] = raw_line.strip()
            doc_counts[normalized] = doc_counts.get(normalized, 0) + 1
        per_doc_lines.append(seen)

    issues: list[Issue] = []
    for doc, seen in zip(ctx.documents, per_doc_lines):
        for normalized, original_line in seen.items():
            doc_count = doc_counts[normalized]
            if doc_count < threshold:
                continue
            snippet = original_line[:BOILERPLATE_LINE_MAX_CHARS]
            issues.append(
                make_issue(
                    ctx,
                    RULE_BOILERPLATE,
                    "noise",
                    Severity.MINOR,
                    f"疑似页眉/页脚或样板行在 {doc_count} 篇文档中重复出现：「{snippet}」",
                    document_id=doc.id,
                    document_title=doc.title,
                    suggestion=SUGGESTION_BOILERPLATE,
                    action="re-ingest",
                    evidence={"line": snippet, "doc_count": doc_count},
                )
            )
    return issues


def rule_mixed_width_punctuation(ctx: RuleContext) -> list[Issue]:
    """KB-NOI-004：同一块内全角与半角标点占比都 ≥ 0.05。"""
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        text = chunk.text
        if not text:
            continue
        fullwidth = sum(text.count(char) for char in FULLWIDTH_PUNCTUATION)
        halfwidth = sum(text.count(char) for char in HALFWIDTH_PUNCTUATION)
        fullwidth_ratio = fullwidth / len(text)
        halfwidth_ratio = halfwidth / len(text)
        if fullwidth_ratio < MIXED_WIDTH_MIN_RATIO or halfwidth_ratio < MIXED_WIDTH_MIN_RATIO:
            continue
        issues.append(
            make_issue(
                ctx,
                RULE_MIXED_WIDTH_PUNCTUATION,
                "noise",
                Severity.MINOR,
                f"文本块全角与半角标点混用（全角 {fullwidth} 个、半角 {halfwidth} 个）",
                chunk_ids=[chunk.id],
                suggestion=SUGGESTION_MIXED_WIDTH,
                action="re-ingest",
                evidence={
                    "fullwidth": fullwidth,
                    "halfwidth": halfwidth,
                    "fullwidth_ratio": round(fullwidth_ratio, 4),
                    "halfwidth_ratio": round(halfwidth_ratio, 4),
                },
            )
        )
    return issues


NOISE_RULES: list[RuleSpec] = [
    RuleSpec(RULE_GARBAGE_CHARS, "noise", Severity.MINOR, rule_garbage_chars),
    RuleSpec(RULE_MOJIBAKE, "noise", Severity.MAJOR, rule_mojibake),
    RuleSpec(RULE_BOILERPLATE, "noise", Severity.MINOR, rule_boilerplate_lines),
    RuleSpec(
        RULE_MIXED_WIDTH_PUNCTUATION,
        "noise",
        Severity.MINOR,
        rule_mixed_width_punctuation,
    ),
]
