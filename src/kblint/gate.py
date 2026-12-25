"""门禁判定共享模块：把报告映射为通过/失败，供 CLI 与 Web 共用。"""

from __future__ import annotations

from kblint.config import Thresholds
from kblint.models import Report, Severity, Status

VALID_FAIL_ON = frozenset({"critical", "major", "minor", "never"})
SEVERITY_RANK: dict[Severity, int] = {
    Severity.MINOR: 0,
    Severity.MAJOR: 1,
    Severity.CRITICAL: 2,
}


def judge_all_failed(report: Report) -> bool:
    """判官启用但所有候选对均调用失败、且无任何成功复核时返回 True。"""
    meta = report.judge_meta
    return meta.enabled and meta.pairs_judged == 0 and meta.pairs_failed > 0


def gate_failure_reasons(report: Report, thresholds: Thresholds) -> list[str]:
    """返回门禁未通过的原因（中文，逐条）；通过时返回空列表。

    判定条件与``evaluate_gate``一致：
    1. ``fail_on_empty`` 且文档数为 0（空知识库不应以 100 分通过门禁）；
    2. ``fail_on_unverified`` 且存在待复核（UNVERIFIED）问题；
    3. ``fail_on != "never"`` 且存在已确认（CONFIRMED）问题、其严重度不低于 ``fail_on``；
    4. ``fail_under`` 非空且健康分低于该值。

    ``fail_on`` 非法时抛出 ``ValueError``（CLI 入口已用 ``ConfigError`` 校验）。
    """
    if thresholds.fail_on not in VALID_FAIL_ON:
        raise ValueError(f"无效的 fail_on 值：{thresholds.fail_on}")

    reasons: list[str] = []
    if thresholds.fail_on_empty and report.stats.documents == 0:
        reasons.append("未发现任何文档（空知识库，fail_on_empty）")
    if thresholds.fail_on_unverified:
        unverified = sum(
            1 for issue in report.issues if issue.status == Status.UNVERIFIED
        )
        if unverified:
            reasons.append(f"存在 {unverified} 个待复核问题（fail_on_unverified）")

    if thresholds.fail_on != "never":
        threshold_rank = SEVERITY_RANK[Severity(thresholds.fail_on)]
        hits = sum(
            1
            for issue in report.issues
            if issue.status == Status.CONFIRMED
            and SEVERITY_RANK[issue.severity] >= threshold_rank
        )
        if hits:
            reasons.append(
                f"存在 {hits} 个不低于 {thresholds.fail_on} 的已确认问题"
                f"（fail_on={thresholds.fail_on}）"
            )

    if thresholds.fail_under is not None and report.score < thresholds.fail_under:
        reasons.append(f"健康分 {report.score} 低于 fail_under={thresholds.fail_under}")

    return reasons


def evaluate_gate(report: Report, thresholds: Thresholds) -> bool:
    """按阈值判定报告是否通过门禁（返回 True 表示通过）。

    判定顺序与 CLI 退出码 1 的条件一致：
    1. ``fail_on_empty`` 且文档数为 0 → 失败；
    2. ``fail_on_unverified`` 且存在待复核（UNVERIFIED）问题 → 失败；
    3. ``fail_on != "never"`` 且存在已确认（CONFIRMED）问题、
       其严重度不低于 ``fail_on`` → 失败；
    4. ``fail_under`` 非空且健康分低于该值 → 失败；
    5. 否则通过。

    ``fail_on`` 非法时抛出 ``ValueError``（CLI 入口已用 ``ConfigError`` 校验）。
    """
    return not gate_failure_reasons(report, thresholds)
