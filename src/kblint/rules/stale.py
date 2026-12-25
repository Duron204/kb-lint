"""过期 / 生命周期类确定性规则（均为文档级）。

- ``KB-STA-001`` 超龄：``metadata["date"]`` 可解析且早于 ``now - stale_max_age_days``。
- ``KB-STA-002`` 多版本并存：去除版本标记并归一化后同族的文档 ≥ 2 篇时，
  除最新一篇外各报一条；最新按 ``date`` → ``version`` → 文档 id 判定。
- ``KB-STA-003`` 已过期：``metadata["expires"]``（或 ``valid_until``）早于今天。
- ``KB-STA-004`` 被取代仍并存：``metadata["superseded_by"]`` 非空，或某文档的
  ``metadata["supersedes"]`` 指向库内仍存在的文档（报在被取代的旧文档上）。
- ``KB-STA-005`` 草稿 / 撤回：``metadata["status"]`` ∈ {draft, withdrawn, archived}。
- ``KB-STA-006`` 复核逾期：``metadata["review_by"]`` 早于今天（默认 minor）。
- ``KB-STA-007`` 未生效：``metadata["effective"]`` 晚于今天。

所有日期比较都相对 ``ctx.now``；字段值容忍 str / int / date / None，
缺失、空白或无法解析时视为不存在。
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

from kblint.models import Document, Issue, Severity
from kblint.rules.base import RuleContext, RuleSpec, make_issue
from kblint.textutil import normalize_text

RULE_STALE_AGE = "KB-STA-001"
RULE_VERSION_FAMILY = "KB-STA-002"
RULE_EXPIRED = "KB-STA-003"
RULE_SUPERSEDED = "KB-STA-004"
RULE_DRAFT_STATUS = "KB-STA-005"
RULE_REVIEW_OVERDUE = "KB-STA-006"
RULE_NOT_YET_EFFECTIVE = "KB-STA-007"

_ISO_DATE_PREFIX_RE = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)")
_CN_DATE_PREFIX_RE = re.compile(r"^(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_VERSION_MARKER_RE = re.compile(
    r"（\s*(?:19|20)\d{2}\s*(?:版|修订|年)?\s*）"
    r"|\(\s*(?:19|20)\d{2}\s*(?:版|修订|年)?\s*\)"
    r"|(?:19|20)\d{2}\s*年?\s*(?:版|修订)"
    r"|[-_—–\s]+v?\d+(?:\.\d+)*\s*$"
    r"|[-_—–\s]+(?:19|20)\d{2}\s*$",
    re.IGNORECASE,
)
_YEAR_HINT_RE = re.compile(r"(?:19|20)\d{2}")
_EDGE_SEPARATORS_RE = re.compile(r"^[\s\-_—–]+|[\s\-_—–]+$")

_NON_ACTIVE_STATUSES = frozenset({"draft", "withdrawn", "archived"})


def parse_iso_date(value: object) -> date | None:
    """解析日期前缀为 ``date``；无法解析或非法日期返回 ``None``，从不抛异常。

    接受 ``date`` / ``datetime`` 对象，以及以 ``YYYY-MM-DD``、``YYYY/MM/DD``、
    ``YYYY年M月D日`` 开头的字符串（如 ``"2024-01-01 00:00:00"``、``"2024年3月1日"``）。
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    match = _ISO_DATE_PREFIX_RE.match(text) or _CN_DATE_PREFIX_RE.match(text)
    if match is None:
        return None
    year, month, day = match.groups()
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def _metadata_text(doc: Document, key: str) -> str | None:
    """读取元数据字段为去空白字符串；缺失或空白返回 ``None``。"""
    value = doc.metadata.get(key)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _document_issue(
    ctx: RuleContext,
    rule_id: str,
    severity: Severity,
    message: str,
    doc: Document,
    *,
    suggestion: str,
    action: str,
    evidence: dict | None = None,
) -> Issue:
    """构造文档级 issue（显式指定 doc.id / doc.title，不带 chunk_ids）。"""
    return make_issue(
        ctx,
        rule_id,
        "stale",
        severity,
        message,
        document_id=doc.id,
        document_title=doc.title,
        suggestion=suggestion,
        action=action,
        evidence=evidence,
    )


def rule_stale_age(ctx: RuleContext) -> list[Issue]:
    """KB-STA-001：文档日期超龄。"""
    max_age_days = ctx.options.stale_max_age_days
    cutoff = ctx.now - timedelta(days=max_age_days)
    issues: list[Issue] = []
    for doc in ctx.documents:
        parsed = parse_iso_date(doc.metadata.get("date"))
        if parsed is None or parsed >= cutoff:
            continue
        age_days = (ctx.now - parsed).days
        issues.append(
            _document_issue(
                ctx,
                RULE_STALE_AGE,
                Severity.MAJOR,
                f"文档日期为 {parsed.isoformat()}，距今已 {age_days} 天，"
                f"超过 {max_age_days} 天的时效上限",
                doc,
                suggestion="确认文档是否仍然有效：仍有效则更新内容后重新入库，已失效则删除或下架",
                action="re-ingest",
                evidence={"date": parsed.isoformat(), "age_days": age_days},
            )
        )
    return issues


def _family_title(doc: Document) -> str:
    """去掉版本标记与残留分隔符并归一化后的文档族名；标题为空时退回文件名。"""
    if isinstance(doc.title, str) and doc.title.strip():
        title = doc.title.strip()
    else:
        title = Path(doc.id).stem
    stripped = _VERSION_MARKER_RE.sub("", title)
    stripped = _EDGE_SEPARATORS_RE.sub("", stripped)
    return normalize_text(stripped)


def _version_key(doc: Document) -> tuple[int, tuple[int, ...]]:
    """把 ``metadata["version"]`` 转为可比较的数字元组；缺失或无法解析排最低。"""
    text = _metadata_text(doc, "version")
    if text is None:
        return (0, ())
    if text[:1] in ("v", "V"):
        text = text[1:]
    parts = re.findall(r"\d+", text)
    if not parts:
        return (0, ())
    return (1, tuple(int(part) for part in parts))


def _year_hint(doc: Document) -> date | None:
    """从标题（缺省用 id）中的 4 位年份推断一个兜底日期，用于缺 date 的版本族。"""
    text = doc.title if isinstance(doc.title, str) and doc.title.strip() else doc.id
    match = _YEAR_HINT_RE.search(text)
    if match is None:
        return None
    return date(int(match.group(0)), 1, 1)


def _effective_date(doc: Document) -> date | None:
    return parse_iso_date(doc.metadata.get("date")) or _year_hint(doc)


def _is_newer(candidate: Document, current: Document) -> bool:
    """成对比较两篇文档的新旧：两边都有版本号时先比版本，再比日期（含年份兜底），最后比 id。

    缺少日期的文档不会自动被当作最旧：若标题/id 含 2026 版等年份，会用该年份兜底；
    两边都缺少可比较信息时退回文档 id（保持稳定的确定性结果）。
    """
    candidate_version = _version_key(candidate)
    current_version = _version_key(current)
    if (
        candidate_version[0]
        and current_version[0]
        and candidate_version[1] != current_version[1]
    ):
        return candidate_version[1] > current_version[1]
    candidate_date = _effective_date(candidate)
    current_date = _effective_date(current)
    if candidate_date is not None and current_date is not None:
        if candidate_date != current_date:
            return candidate_date > current_date
    elif candidate_date is not None:
        # 只有一方有日期（含标题年份）时，有明确日期的一方视为更新。
        return True
    elif current_date is not None:
        return False
    return candidate.id > current.id


def rule_version_family(ctx: RuleContext) -> list[Issue]:
    """KB-STA-002：同一文档族多版本并存时，对除最新外的旧版本各报一条。"""
    families: dict[str, list[int]] = {}
    for index, doc in enumerate(ctx.documents):
        family = _family_title(doc)
        if not family:
            continue
        families.setdefault(family, []).append(index)

    newest_by_index: dict[int, tuple[str, Document]] = {}
    for family, indices in families.items():
        if len(indices) < 2:
            continue
        newest_index = indices[0]
        for index in indices[1:]:
            if _is_newer(ctx.documents[index], ctx.documents[newest_index]):
                newest_index = index
        newest = ctx.documents[newest_index]
        for index in indices:
            if index != newest_index:
                newest_by_index[index] = (family, newest)

    issues: list[Issue] = []
    for index, doc in enumerate(ctx.documents):
        entry = newest_by_index.get(index)
        if entry is None:
            continue
        family, newest = entry
        newest_label = newest.title or newest.id
        issues.append(
            _document_issue(
                ctx,
                RULE_VERSION_FAMILY,
                Severity.MAJOR,
                f"与更新版本《{newest_label}》并存（同一文档族「{family}」）",
                doc,
                suggestion="确认最新版本内容完整后删除旧版本，或将其标记为已废止，避免检索命中过期内容",
                action="delete",
                evidence={"family": family, "newest": newest.id},
            )
        )
    return issues


def rule_expired(ctx: RuleContext) -> list[Issue]:
    """KB-STA-003：``expires``（缺失时退回 ``valid_until``）早于今天。"""
    issues: list[Issue] = []
    for doc in ctx.documents:
        parsed = None
        for key in ("expires", "valid_until"):
            parsed = parse_iso_date(doc.metadata.get(key))
            if parsed is not None:
                break
        if parsed is None or parsed >= ctx.now:
            continue
        issues.append(
            _document_issue(
                ctx,
                RULE_EXPIRED,
                Severity.MAJOR,
                f"文档已于 {parsed.isoformat()} 过期",
                doc,
                suggestion="文档已超过有效期，请更新有效期或删除 / 下架该文档",
                action="delete",
                evidence={"expires": parsed.isoformat()},
            )
        )
    return issues


def rule_superseded(ctx: RuleContext) -> list[Issue]:
    """KB-STA-004：已被取代但仍留在库中的文档，每篇文档至多一条。"""
    superseded: dict[str, str] = {}
    for doc in ctx.documents:
        ref = _metadata_text(doc, "superseded_by")
        if ref is not None and doc.id not in superseded:
            superseded[doc.id] = ref

    known_ids = {doc.id for doc in ctx.documents}
    for doc in ctx.documents:
        target_id = _metadata_text(doc, "supersedes")
        if target_id is None or target_id == doc.id or target_id not in known_ids:
            continue
        if target_id not in superseded:
            superseded[target_id] = doc.id

    issues: list[Issue] = []
    for doc in ctx.documents:
        ref = superseded.get(doc.id)
        if ref is None:
            continue
        issues.append(
            _document_issue(
                ctx,
                RULE_SUPERSEDED,
                Severity.MAJOR,
                f"文档已被 {ref} 取代，但旧版本仍留在知识库中",
                doc,
                suggestion="确认新版本已入库后删除旧版本，或将旧版本标记为已废止",
                action="delete",
                evidence={"superseded_by": ref},
            )
        )
    return issues


def rule_non_active_status(ctx: RuleContext) -> list[Issue]:
    """KB-STA-005：状态为草稿 / 撤回 / 归档的文档。"""
    issues: list[Issue] = []
    for doc in ctx.documents:
        status = _metadata_text(doc, "status")
        if status is None:
            continue
        normalized = status.lower()
        if normalized not in _NON_ACTIVE_STATUSES:
            continue
        issues.append(
            _document_issue(
                ctx,
                RULE_DRAFT_STATUS,
                Severity.MAJOR,
                f"文档状态为 {normalized}，属于草稿 / 撤回 / 归档内容，不应作为有效知识保留",
                doc,
                suggestion="确认文档是否仍在使用：草稿完善后重新入库，已撤回或归档的请从知识库中删除",
                action="delete",
                evidence={"status": normalized},
            )
        )
    return issues


def rule_review_overdue(ctx: RuleContext) -> list[Issue]:
    """KB-STA-006：复核截止日期已过（默认 minor）。"""
    issues: list[Issue] = []
    for doc in ctx.documents:
        parsed = parse_iso_date(doc.metadata.get("review_by"))
        if parsed is None or parsed >= ctx.now:
            continue
        issues.append(
            _document_issue(
                ctx,
                RULE_REVIEW_OVERDUE,
                Severity.MINOR,
                f"文档复核截止日期 {parsed.isoformat()} 已过，尚未完成复核",
                doc,
                suggestion="请尽快安排复核，确认内容仍然有效后更新复核日期",
                action="review",
                evidence={"review_by": parsed.isoformat()},
            )
        )
    return issues


def rule_not_yet_effective(ctx: RuleContext) -> list[Issue]:
    """KB-STA-007：生效日期晚于今天。"""
    issues: list[Issue] = []
    for doc in ctx.documents:
        parsed = parse_iso_date(doc.metadata.get("effective"))
        if parsed is None or parsed <= ctx.now:
            continue
        issues.append(
            _document_issue(
                ctx,
                RULE_NOT_YET_EFFECTIVE,
                Severity.MAJOR,
                f"文档生效日期为 {parsed.isoformat()}，当前尚未生效",
                doc,
                suggestion="建议待生效后再入库，或确认生效日期是否填写有误",
                action="delete",
                evidence={"effective": parsed.isoformat()},
            )
        )
    return issues


STALE_RULES: list[RuleSpec] = [
    RuleSpec(RULE_STALE_AGE, "stale", Severity.MAJOR, rule_stale_age),
    RuleSpec(RULE_VERSION_FAMILY, "stale", Severity.MAJOR, rule_version_family),
    RuleSpec(RULE_EXPIRED, "stale", Severity.MAJOR, rule_expired),
    RuleSpec(RULE_SUPERSEDED, "stale", Severity.MAJOR, rule_superseded),
    RuleSpec(RULE_DRAFT_STATUS, "stale", Severity.MAJOR, rule_non_active_status),
    RuleSpec(RULE_REVIEW_OVERDUE, "stale", Severity.MINOR, rule_review_overdue),
    RuleSpec(RULE_NOT_YET_EFFECTIVE, "stale", Severity.MAJOR, rule_not_yet_effective),
]
