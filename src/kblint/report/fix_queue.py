"""修复队列 Markdown 输出：按文档分组，每条问题附动作。

- 文档分组标题取 ``document_title or document_id``，两者都为空时归入
  ``未归属文档``；分组顺序与组内顺序均按 issue 首次出现顺序，结果确定。
- 每条问题写成 ``- [<action>] #<issue.id> <message>``；``action`` 为空时按
  分类推断默认动作。
"""

from __future__ import annotations

from kblint.models import Issue, Report

DEFAULT_ACTIONS: dict[str, str] = {
    "duplicate": "delete",
    "stale": "delete",
    "chunking": "re-chunk",
    "noise": "re-ingest",
    "metadata": "re-ingest",
    "sensitive": "review",
    "conflict": "review",
}


def default_action(category: str) -> str:
    """按分类推断默认动作；未知分类回退为 ``review``。"""
    return DEFAULT_ACTIONS.get(category, "review")


def _document_heading(issue: Issue) -> str:
    return issue.document_title or issue.document_id or "未归属文档"


def _one_line(text: str) -> str:
    return " ".join(text.splitlines())


def render_fix_queue(report: Report) -> str:
    """把报告渲染为按文档分组的 Markdown 修复队列。"""
    groups: dict[str, list[Issue]] = {}
    for issue in report.issues:
        groups.setdefault(_document_heading(issue), []).append(issue)

    lines = ["# 修复队列", f"> 健康分 {report.score} · 共 {len(report.issues)} 条问题"]
    for heading, issues in groups.items():
        lines.append("")
        lines.append(f"## {_one_line(heading)}")
        for issue in issues:
            action = issue.action or default_action(issue.category)
            lines.append(f"- [{action}] #{issue.id} {_one_line(issue.message)}")
    return "\n".join(lines) + "\n"
