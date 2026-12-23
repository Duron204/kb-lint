"""JSON 报告输出：直接导出 Report 模型，中文保持原样不转义。"""

from __future__ import annotations

from kblint.models import Report


def to_json(report: Report) -> str:
    """把报告序列化为带缩进的 JSON 字符串（UTF-8 中文原字面量）。"""
    return report.model_dump_json(indent=2)
