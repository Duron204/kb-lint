"""SARIF 2.1.0 输出：供代码扫描与 CI 平台消费。"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from kblint.models import Issue, Report, Severity, Status

SEVERITY_TO_LEVEL: dict[str, str] = {
    Severity.CRITICAL.value: "error",
    Severity.MAJOR.value: "warning",
    Severity.MINOR.value: "note",
}

RULE_DESCRIPTIONS: dict[str, str] = {
    "KB-DUP-001": "精确重复块",
    "KB-DUP-002": "近重复块",
    "KB-DUP-003": "重复文档",
    "KB-DUP-004": "同义重复（判官确认）",
    "KB-STA-001": "文档超龄",
    "KB-STA-002": "多版本并存",
    "KB-STA-003": "文档已过期",
    "KB-STA-004": "被取代文档仍并存",
    "KB-STA-005": "草稿或已撤回文档",
    "KB-STA-006": "复核逾期",
    "KB-STA-007": "尚未生效",
    "KB-CHK-001": "表格被切断",
    "KB-CHK-002": "孤立标题",
    "KB-CHK-003": "文本块过短或过长",
    "KB-CHK-004": "文本块被截断",
    "KB-NOI-001": "乱码字符",
    "KB-NOI-002": "乱码串",
    "KB-NOI-003": "重复页眉页脚",
    "KB-NOI-004": "全半角标点混杂",
    "KB-MET-001": "缺失元数据字段",
    "KB-SEN-001": "身份证号",
    "KB-SEN-002": "银行卡号",
    "KB-SEN-003": "手机号",
    "KB-SEN-004": "邮箱",
    "KB-CON-001": "数字或日期矛盾",
}


def _artifact_uri(issue: Issue) -> str:
    if issue.document_id:
        uri = issue.document_id
    elif issue.chunk_ids:
        uri = issue.chunk_ids[0]
    else:
        uri = ""
    return quote(uri, safe="/")


def to_sarif(report: Report) -> dict[str, Any]:
    """把报告渲染为 SARIF 2.1.0 字典；已驳回（dismissed）issue 不输出。"""
    issues = [issue for issue in report.issues if issue.status != Status.DISMISSED]
    rules: list[dict[str, Any]] = []
    seen_rules: set[str] = set()
    results: list[dict[str, Any]] = []
    for issue in issues:
        if issue.rule_id not in seen_rules:
            seen_rules.add(issue.rule_id)
            rules.append(
                {
                    "id": issue.rule_id,
                    "shortDescription": {
                        "text": RULE_DESCRIPTIONS.get(issue.rule_id, issue.rule_id)
                    },
                }
            )
        results.append(
            {
                "ruleId": issue.rule_id,
                "level": SEVERITY_TO_LEVEL.get(issue.severity.value, "warning"),
                "message": {"text": issue.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": _artifact_uri(issue)}
                        }
                    }
                ],
            }
        )
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "kblint",
                        "version": report.tool_version,
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }
