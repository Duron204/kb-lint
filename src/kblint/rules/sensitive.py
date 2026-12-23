"""敏感信息确定性规则（块级，``action="review"``）与脱敏 / 校验辅助函数。

- ``KB-SEN-001`` 身份证（critical）：18 位候选且 GB 11643 校验位合法。
- ``KB-SEN-002`` 银行卡（critical）：16–19 位数字且 Luhn 校验通过；与校验位合法的
  身份证候选位置重叠的候选一律跳过，避免把 18 位身份证重复报成银行卡；
  全数字但校验位不合法的 18 位数字仍按银行卡判定。
- ``KB-SEN-003`` 手机号（major）：``(?<!\\d)1[3-9]\\d{9}(?!\\d)``。
- ``KB-SEN-004`` 邮箱（major）。

所有规则的 ``message``、``suggestion`` 与 ``evidence`` 只包含脱敏后的值：
``evidence={"matches": [{"kind": ..., "masked": ...}], "count": n}``，同一块同一
规则合并为一条 issue，匹配顺序与块内出现顺序一致。
"""

from __future__ import annotations

import re

from kblint.models import Issue, Severity
from kblint.rules.base import RuleContext, RuleSpec, make_issue

RULE_ID_CARD = "KB-SEN-001"
RULE_BANK_CARD = "KB-SEN-002"
RULE_PHONE = "KB-SEN-003"
RULE_EMAIL = "KB-SEN-004"

_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK_CHARS = "10X98765432"

_ID_CANDIDATE_RE = re.compile(r"(?<![0-9A-Za-z])[0-9]{17}[0-9Xx](?![0-9A-Za-z])")
_BANK_CANDIDATE_RE = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

SUGGESTION_SENSITIVE = "对敏感信息脱敏或删除后再入库"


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


def rule_id_card(ctx: RuleContext) -> list[Issue]:
    """KB-SEN-001：校验位合法的 18 位身份证号。"""
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        matches = [
            match.group(0)
            for match in _ID_CANDIDATE_RE.finditer(chunk.text)
            if valid_id_card(match.group(0))
        ]
        if not matches:
            continue
        issues.append(
            _make_sensitive_issue(
                ctx,
                chunk.id,
                RULE_ID_CARD,
                Severity.CRITICAL,
                "身份证号",
                "id_card",
                [mask_sensitive("id_card", value) for value in matches],
            )
        )
    return issues


def rule_bank_card(ctx: RuleContext) -> list[Issue]:
    """KB-SEN-002：Luhn 通过的 16–19 位银行卡号（跳过合法身份证位置）。"""
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        text = chunk.text
        id_spans = [
            match.span()
            for match in _ID_CANDIDATE_RE.finditer(text)
            if valid_id_card(match.group(0))
        ]
        matches: list[str] = []
        for match in _BANK_CANDIDATE_RE.finditer(text):
            if any(_spans_overlap(match.span(), span) for span in id_spans):
                continue
            if luhn_valid(match.group(0)):
                matches.append(match.group(0))
        if not matches:
            continue
        issues.append(
            _make_sensitive_issue(
                ctx,
                chunk.id,
                RULE_BANK_CARD,
                Severity.CRITICAL,
                "银行卡号",
                "bank_card",
                [mask_sensitive("bank_card", value) for value in matches],
            )
        )
    return issues


def rule_phone(ctx: RuleContext) -> list[Issue]:
    """KB-SEN-003：中国大陆手机号。"""
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        matches = [match.group(0) for match in _PHONE_RE.finditer(chunk.text)]
        if not matches:
            continue
        issues.append(
            _make_sensitive_issue(
                ctx,
                chunk.id,
                RULE_PHONE,
                Severity.MAJOR,
                "手机号",
                "phone",
                [mask_sensitive("phone", value) for value in matches],
            )
        )
    return issues


def rule_email(ctx: RuleContext) -> list[Issue]:
    """KB-SEN-004：电子邮箱地址。"""
    issues: list[Issue] = []
    for chunk in ctx.chunks:
        matches = [match.group(0) for match in _EMAIL_RE.finditer(chunk.text)]
        if not matches:
            continue
        issues.append(
            _make_sensitive_issue(
                ctx,
                chunk.id,
                RULE_EMAIL,
                Severity.MAJOR,
                "邮箱地址",
                "email",
                [mask_sensitive("email", value) for value in matches],
            )
        )
    return issues


SENSITIVE_RULES: list[RuleSpec] = [
    RuleSpec(RULE_ID_CARD, "sensitive", Severity.CRITICAL, rule_id_card),
    RuleSpec(RULE_BANK_CARD, "sensitive", Severity.CRITICAL, rule_bank_card),
    RuleSpec(RULE_PHONE, "sensitive", Severity.MAJOR, rule_phone),
    RuleSpec(RULE_EMAIL, "sensitive", Severity.MAJOR, rule_email),
]
