"""HTML 报告渲染：单文件离线、内联样式，Jinja2 自动转义所有变量。"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader

from kblint.models import CATEGORIES, Issue, Report, Status
from kblint.report.fix_queue import action_label, default_action

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

CATEGORY_LABELS: dict[str, str] = {
    "duplicate": "重复",
    "stale": "过期",
    "chunking": "切块断裂",
    "noise": "编码噪声",
    "metadata": "缺失元数据",
    "sensitive": "敏感信息",
    "conflict": "矛盾候选",
}

SEVERITY_LABELS: dict[str, str] = {
    "critical": "严重",
    "major": "主要",
    "minor": "轻微",
}

STATUS_LABELS: dict[str, str] = {
    "confirmed": "已确认",
    "unverified": "待复核",
    "dismissed": "已忽略",
}

CONFLICT_RULE_ID = "KB-CON-001"

EVIDENCE_LABELS: dict[str, str] = {
    "ratio": "噪声比例",
    "count": "数量",
    "matches": "命中内容",
    "line": "行内容",
    "doc_count": "出现文档数",
    "similarity": "相似度",
    "document_ids": "文档 ID",
    "missing": "缺失字段",
    "position": "位置",
    "table_rows": "表格行数",
    "heading": "标题",
    "ending": "结尾",
    "length": "长度",
    "threshold": "阈值",
    "kind": "类型",
    "fullwidth": "全角标点数",
    "halfwidth": "半角标点数",
    "fullwidth_ratio": "全角占比",
    "halfwidth_ratio": "半角占比",
    "date": "日期",
    "age_days": "逾期天数",
    "expires": "过期日期",
    "superseded_by": "被替代为",
    "status": "状态",
    "review_by": "复核日期",
    "effective": "生效日期",
    "family": "文档系列",
    "newest": "最新文档",
}


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _format_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return f"{value:g}"
    if value is None:
        return "—"
    return str(value)


def _format_value(value: Any) -> str:
    if isinstance(value, dict):
        return "，".join(f"{key}: {_format_value(item)}" for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return "、".join(_format_value(item) for item in value)
    return _format_scalar(value)


def _snippet(text: Any, value: Any, label: str) -> dict[str, str]:
    return {
        "label": label,
        "text": "" if text is None else _format_value(text),
        "value": "" if value in (None, "") else _format_value(value),
    }


def _format_evidence_value(key: str, value: Any) -> str:
    if key == "missing" and isinstance(value, (list, tuple)):
        return "、".join(_format_value(item) for item in value)
    if key == "matches" and isinstance(value, (list, tuple)):
        lines: list[str] = []
        for item in value:
            if isinstance(item, dict) and "kind" in item and "masked" in item:
                lines.append(f"{_format_value(item['kind'])}: {_format_value(item['masked'])}")
            else:
                lines.append(_format_value(item))
        return "\n".join(lines)
    return _format_value(value)


def _issue_view(issue: Issue) -> dict[str, Any]:
    """把 Issue 整理成模板视图；对任意 evidence 结构都做防御式渲染。"""
    evidence = issue.evidence if isinstance(issue.evidence, dict) else {}
    snippets: list[dict[str, str]] = []
    snippet_keys: set[str] = {"judge_reason"}
    has_sides = "a" in evidence or "b" in evidence
    if has_sides:
        for key, value_key, label in (("a", "a_value", "原文 A"), ("b", "b_value", "原文 B")):
            if key in evidence:
                snippets.append(_snippet(evidence[key], evidence.get(value_key), label))
                snippet_keys.update({key, value_key})
    raw_snippet = evidence.get("text")
    snippet_text = raw_snippet if isinstance(raw_snippet, str) and raw_snippet.strip() else ""
    if snippet_text:
        snippet_keys.add("text")
    similarity = ""
    if has_sides and not _is_empty(evidence.get("similarity")):
        similarity = _format_value(evidence["similarity"])
        snippet_keys.add("similarity")
    evidence_items: list[tuple[str, str]] = []
    for key, value in evidence.items():
        if key in snippet_keys or _is_empty(value):
            continue
        evidence_items.append(
            (EVIDENCE_LABELS.get(str(key), str(key)), _format_evidence_value(str(key), value))
        )
    judge_reason = evidence.get("judge_reason")
    return {
        "id": issue.id,
        "rule_id": issue.rule_id,
        "category": issue.category,
        "category_label": CATEGORY_LABELS.get(issue.category, issue.category),
        "severity": issue.severity.value,
        "severity_label": SEVERITY_LABELS.get(issue.severity.value, issue.severity.value),
        "status": issue.status.value,
        "status_label": STATUS_LABELS.get(issue.status.value, issue.status.value),
        "message": issue.message,
        "suggestion": issue.suggestion,
        "action": issue.action or default_action(issue.category),
        "location_title": issue.document_title or issue.document_id or "未归属文档",
        "chunk_ids": list(issue.chunk_ids),
        "snippets": snippets,
        "similarity": similarity,
        "snippet_text": snippet_text,
        "evidence_items": evidence_items,
        "judge_reason": str(judge_reason) if judge_reason else "",
    }


def render_html(report: Report) -> str:
    """把报告渲染为一个完全离线的单文件 HTML 字符串。"""
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("report.html.j2")
    categories = [
        {
            "key": category,
            "label": CATEGORY_LABELS[category],
            "score": report.category_scores.get(category, 0),
        }
        for category in CATEGORIES
    ]
    severity_counts = {
        key: int(report.stats.counts_by_severity.get(key, 0))
        for key in ("critical", "major", "minor")
    }
    conflict_unverified = sum(
        1
        for issue in report.issues
        if issue.rule_id == CONFLICT_RULE_ID and issue.status == Status.UNVERIFIED
    )
    action_counts = Counter(
        issue.action or default_action(issue.category) for issue in report.issues
    )
    action_summary = [
        {"action": action, "label": action_label(action), "count": action_counts[action]}
        for action in ("review", "re-ingest", "re-chunk", "delete")
        if action_counts[action]
    ]
    for action in sorted(action_counts):
        if action not in {"review", "re-ingest", "re-chunk", "delete"}:
            action_summary.append(
                {"action": action, "label": action_label(action), "count": action_counts[action]}
            )
    return template.render(
        report=report,
        categories=categories,
        severity_counts=severity_counts,
        conflict_unverified=conflict_unverified,
        action_summary=action_summary,
        issues=[_issue_view(issue) for issue in report.issues],
    )
