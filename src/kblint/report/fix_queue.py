"""修复队列 Markdown 输出：按文档分组，每条问题附动作。

- 文档分组标题取 ``document_title or document_id``，两者都为空时归入
  ``未归属文档``；分组顺序与组内顺序均按 issue 首次出现顺序，结果确定。
- 每条问题写成 ``- [<action>] #<issue.id> <message>``；``action`` 为空时按
  分类推断默认动作。
"""

from __future__ import annotations

from kblint.models import Issue, Report

ACTION_LABELS: dict[str, str] = {
    "delete": "删除",
    "re-chunk": "重切",
    "re-ingest": "重新入库",
    "review": "人工复核",
    "re-embed": "重新嵌入",
}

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


def action_label(action: str) -> str:
    """把修复动作代码转成中文标签；未知动作原样返回。"""
    return ACTION_LABELS.get(action, action)


def _document_heading(issue: Issue) -> str:
    title = issue.document_title.strip() if isinstance(issue.document_title, str) else ""
    doc_id = issue.document_id.strip() if isinstance(issue.document_id, str) else ""
    if title and doc_id and title != doc_id:
        return f"{title}（{doc_id}）"
    return title or doc_id or "未归属文档"


def _one_line(text: str) -> str:
    return " ".join(text.splitlines())


def render_fix_queue(report: Report) -> str:
    """把报告渲染为按文档分组的 Markdown 修复队列。"""
    groups: dict[str, list[Issue]] = {}
    for issue in report.issues:
        groups.setdefault(_document_heading(issue), []).append(issue)

    lines = ["# 修复队列", f"> 健康分 {report.score} · 共 {len(report.issues)} 条问题"]
    if report.gate_passed is not None:
        lines.append(f"> 门禁：{'通过' if report.gate_passed else '未通过'}")
        for reason in report.gate_reasons:
            lines.append(f"> - {_one_line(reason)}")
    if report.stats.documents == 0:
        lines.append("> 注意：未发现任何文档（空知识库），健康分不代表知识库通过体检。")
    for heading, issues in groups.items():
        lines.append("")
        lines.append(f"## {_one_line(heading)}")
        for issue in issues:
            action = issue.action or default_action(issue.category)
            lines.append(f"- [{action}] #{issue.id} {_one_line(issue.message)}")
    return "\n".join(lines) + "\n"
