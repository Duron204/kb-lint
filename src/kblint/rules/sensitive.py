"""敏感信息确定性规则（块级，``action="review"``）与脱敏 / 校验辅助函数。

- ``KB-SEN-001`` 身份证（critical）：18 位候选且 GB 11643 校验位合法。
- ``KB-SEN-002`` 银行卡（critical）：16–19 位数字且 Luhn 校验通过；与校验位合法的
  身份证候选位置重叠的候选一律跳过，避免把 18 位身份证重复报成银行卡；
  紧邻“订单号 / 单号 / 发票号 / 流水号 / 编号”等标识的纯数字不按银行卡报告。
- ``KB-SEN-003`` 手机号（major）：11 位大陆手机号，允许可选 ``+86`` / ``0086``
  前缀以及空格 / 连字符分组。
- ``KB-SEN-004`` 邮箱（major）。

匹配前做 NFKC 归一化（全角字母数字和标点转为半角），并把匹配范围映射回原文，
因此分组银行卡号、``138-1234-5678`` 与全角邮箱都能识别并脱敏。所有规则的
``message``、``suggestion`` 与 ``evidence`` 只包含脱敏后的值：
``evidence={"matches": [{"kind": ..., "masked": ...}], "count": n}``，同一块同一
规则合并为一条 issue，匹配顺序与块内出现顺序一致。

``redact_sensitive(text)`` 供流水线与报告兜底使用：把任意文本中的敏感值替换为
脱敏形式，避免非 sensitive 规则的原文片段泄露原始敏感信息。
"""

from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple

from kblint.models import Issue, Severity
from kblint.rules.base import RuleContext, RuleSpec, make_issue

RULE_ID_CARD = "KB-SEN-001"
RULE_BANK_CARD = "KB-SEN-002"
RULE_PHONE = "KB-SEN-003"
RULE_EMAIL = "KB-SEN-004"

_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK_CHARS = "10X98765432"

# 18 位身份证：允许数字之间出现空格或连字符分组（如 110105 19491231 002X）。
_ID_CANDIDATE_RE = re.compile(
    r"(?<![0-9A-Za-z])[0-9](?:[ -]?[0-9]){16}[ -]?[0-9Xx](?![0-9A-Za-z])"
)
# 16–19 位银行卡：允许空格 / 连字符分组，且末尾不能紧跟更多数字。
_BANK_CANDIDATE_RE = re.compile(
    r"(?<!\d)\d(?:[ -]?\d){15,18}(?![ -]?\d)"
)
# 11 位大陆手机号：可选 +86 / 0086 前缀，允许空格 / 连字符分组。
_PHONE_RE = re.compile(
    r"(?<!\d)(?:(?:\+?86|0086)[ -]?)?1[3-9]\d(?:[ -]?\d){8}(?![ -]?\d)"
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# 紧邻这些标识的纯数字更可能是订单 / 流水 / 发票编号，不按银行卡报告。
_NON_CARD_CONTEXT_RE = re.compile(
    r"(?:订单号?|单号|发票号?|流水号|工单号?|运单号?|快递单号|合同号?|"
    r"编号|序列号|请求号)\s*[:：#]?\s*$"
)

SUGGESTION_SENSITIVE = "对敏感信息脱敏或删除后再入库"


class SensitiveMatch(NamedTuple):
    """原文坐标下的一次敏感信息命中。"""

    start: int
    end: int
    kind: str
    masked: str


def mask_sensitive(kind: str, value: str) -> str:
    """按类型脱敏敏感值；未知类型或过短值返回 ``"***"``，绝不返回原始值。"""
    if kind in ("id_card", "bank_card"):
        if len(value) <= 7:
            return "***"
        return value[:3] + "*" * (len(value) - 7) + value[-4:]
    if kind == "phone":
        if len(value) <= 7:
            return "***"
        return value[:3] + "****" + value[-4:]
    if kind == "email":
        if "@" not in value:
            return "***"
        local, domain = value.rsplit("@", 1)
        if not local or not domain:
            return "***"
        return local[0] + "***@" + domain
    return "***"


def valid_id_card(s: str) -> bool:
    """18 位居民身份证号校验：前 17 位 ASCII 数字 + GB 11643 校验位。"""
    if not isinstance(s, str) or len(s) != 18:
        return False
    body, check = s[:17], s[17]
    if not (body.isascii() and body.isdigit()):
        return False
    if not (check.isascii() and (check.isdigit() or check in "Xx")):
        return False
    total = sum(int(ch) * weight for ch, weight in zip(body, _ID_WEIGHTS))
    return _ID_CHECK_CHARS[total % 11] == check.upper()


def luhn_valid(s: str) -> bool:
    """非空 ASCII 数字串的 Luhn 校验。"""
    if not isinstance(s, str) or not s or not (s.isascii() and s.isdigit()):
        return False
    total = 0
    for index, char in enumerate(reversed(s)):
        digit = ord(char) - ord("0")
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _spans_overlap(first: tuple[int, int], second: tuple[int, int]) -> bool:
    return first[0] < second[1] and second[0] < first[1]


def _normalized_view(text: str) -> tuple[str, list[tuple[int, int]]]:
    """NFKC 归一化文本，并记录每个归一化字符对应的原文起止下标。"""
    chars: list[str] = []
    spans: list[tuple[int, int]] = []
    for index, char in enumerate(text):
        normalized = unicodedata.normalize("NFKC", char)
        for item in normalized:
            chars.append(item)
            spans.append((index, index + 1))
    return "".join(chars), spans


def _original_span(
    spans: list[tuple[int, int]], start: int, end: int
) -> tuple[int, int]:
    return spans[start][0], spans[end - 1][1]


def _compact_digits(value: str) -> str:
    compact = re.sub(r"[ -]", "", value)
    return compact


def _compact_phone(value: str) -> str:
    compact = re.sub(r"[ -]", "", value)
    for prefix in ("+86", "0086", "86"):
        if compact.startswith(prefix) and len(compact) == len(prefix) + 11:
            return compact[len(prefix) :]
    return compact


def find_sensitive_matches(text: str) -> list[SensitiveMatch]:
    """扫描文本中的全部敏感信息命中（按原文出现顺序，已按优先级去重）。

    优先级：邮箱 → 身份证 → 银行卡 → 手机号；后三者的命中范围如果与更高优先级
    命中重叠会被跳过，避免邮箱中的数字或 18 位身份证被重复报告。
    """
    if not text:
        return []
    normalized, spans = _normalized_view(text)
    accepted: list[tuple[int, int, str, str]] = []

    def overlaps(start: int, end: int) -> bool:
        return any(_spans_overlap((start, end), (s, e)) for s, e, _, _ in accepted)

    for match in _EMAIL_RE.finditer(normalized):
        start, end = _original_span(spans, *match.span())
        accepted.append(
            (start, end, "email", mask_sensitive("email", match.group(0)))
        )

    for match in _ID_CANDIDATE_RE.finditer(normalized):
        compact = _compact_digits(match.group(0))
        if not valid_id_card(compact):
            continue
        start, end = _original_span(spans, *match.span())
        if overlaps(start, end):
            continue
        accepted.append(
            (start, end, "id_card", mask_sensitive("id_card", compact))
        )

    id_spans = [(s, e) for s, e, kind, _ in accepted if kind == "id_card"]
    for match in _BANK_CANDIDATE_RE.finditer(normalized):
        compact = _compact_digits(match.group(0))
        if not (16 <= len(compact) <= 19) or not luhn_valid(compact):
            continue
        start, end = _original_span(spans, *match.span())
        if overlaps(start, end):
            continue
        if any(_spans_overlap((start, end), span) for span in id_spans):
            continue
        prefix = text[max(0, start - 16) : start]
        if _NON_CARD_CONTEXT_RE.search(prefix):
            continue
        accepted.append(
            (start, end, "bank_card", mask_sensitive("bank_card", compact))
        )

    for match in _PHONE_RE.finditer(normalized):
        compact = _compact_phone(match.group(0))
        if len(compact) != 11:
            continue
        start, end = _original_span(spans, *match.span())
        if overlaps(start, end):
            continue
        accepted.append(
            (start, end, "phone", mask_sensitive("phone", compact))
        )

    accepted.sort(key=lambda item: (item[0], item[1]))
    return [
        SensitiveMatch(start=start, end=end, kind=kind, masked=masked)
        for start, end, kind, masked in accepted
    ]


def redact_sensitive(text: str) -> str:
    """把文本中的敏感值替换为脱敏形式；没有命中时原样返回。"""
    if not text:
        return text
    matches = find_sensitive_matches(text)
    if not matches:
        return text
    parts: list[str] = []
    cursor = 0
    for match in matches:
        parts.append(text[cursor : match.start])
        parts.append(match.masked)
        cursor = match.end
    parts.append(text[cursor:])
    return "".join(parts)


def _make_sensitive_issue(
    ctx: RuleContext,
    chunk_id: str,
    rule_id: str,
    severity: Severity,
    label: str,
    kind: str,
    masked_values: list[str],
) -> Issue:
    return make_issue(
        ctx,
        rule_id,
        "sensitive",
        severity,
        f"发现疑似{label}：{'、'.join(masked_values)}",
        chunk_ids=[chunk_id],
        suggestion=SUGGESTION_SENSITIVE,
        action="review",
        evidence={
            "matches": [{"kind": kind, "masked": value} for value in masked_values],
            "count": len(masked_values),
        },
    )


def _issue_for_kind(
    ctx: RuleContext,
    rule_id: str,
    severity: Severity,
    label: str,
    kind: str,
) -> list[Issue]:
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        matches = [
            match.masked
            for match in find_sensitive_matches(chunk.text)
            if match.kind == kind
        ]
        if not matches:
            continue
        issues.append(
            _make_sensitive_issue(
                ctx,
                chunk.id,
                rule_id,
                severity,
                label,
                kind,
                matches,
            )
        )
    return issues


def rule_id_card(ctx: RuleContext) -> list[Issue]:
    """KB-SEN-001：校验位合法的 18 位身份证号。"""
    return _issue_for_kind(ctx, RULE_ID_CARD, Severity.CRITICAL, "身份证号", "id_card")


def rule_bank_card(ctx: RuleContext) -> list[Issue]:
    """KB-SEN-002：Luhn 通过的 16–19 位银行卡号（跳过合法身份证位置与订单号）。"""
    return _issue_for_kind(
        ctx, RULE_BANK_CARD, Severity.CRITICAL, "银行卡号", "bank_card"
    )


def rule_phone(ctx: RuleContext) -> list[Issue]:
    """KB-SEN-003：中国大陆手机号。"""
    return _issue_for_kind(ctx, RULE_PHONE, Severity.MAJOR, "手机号", "phone")


def rule_email(ctx: RuleContext) -> list[Issue]:
    """KB-SEN-004：电子邮箱地址。"""
    return _issue_for_kind(ctx, RULE_EMAIL, Severity.MAJOR, "邮箱地址", "email")


SENSITIVE_RULES: list[RuleSpec] = [
    RuleSpec(RULE_ID_CARD, "sensitive", Severity.CRITICAL, rule_id_card),
    RuleSpec(RULE_BANK_CARD, "sensitive", Severity.CRITICAL, rule_bank_card),
    RuleSpec(RULE_PHONE, "sensitive", Severity.MAJOR, rule_phone),
    RuleSpec(RULE_EMAIL, "sensitive", Severity.MAJOR, rule_email),
]
