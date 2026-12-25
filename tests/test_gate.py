"""门禁判定共享模块 kblint.gate 的测试。"""

from __future__ import annotations

import pytest

from kblint.config import Thresholds
from kblint.gate import (
    SEVERITY_RANK,
    VALID_FAIL_ON,
    evaluate_gate,
    gate_failure_reasons,
    judge_all_failed,
)
from kblint.models import Issue, JudgeMeta, Report, RunStats, Severity, Status


def make_report(
    *,
    issues: list[Issue] | None = None,
    score: int = 100,
    judge: JudgeMeta | None = None,
    documents: int = 1,
) -> Report:
    """构造最小 Report；issues / judge 缺省为空与未启用。"""
    return Report(
        tool_version="0.1.0",
        source_label="files:docs",
        created_at="2026-12-22T10:00:00+00:00",
        score=score,
        issues=list(issues or []),
        stats=RunStats(documents=documents, chunks=documents),
        judge_meta=judge if judge is not None else JudgeMeta(),
    )


def make_issue(severity: Severity, status: Status = Status.CONFIRMED) -> Issue:
    return Issue(
        rule_id="KB-TEST-001",
        category="noise",
        severity=severity,
        status=status,
        message="测试问题",
    )


def test_exports() -> None:
    assert VALID_FAIL_ON == frozenset({"critical", "major", "minor", "never"})
    assert SEVERITY_RANK == {
        Severity.MINOR: 0,
        Severity.MAJOR: 1,
        Severity.CRITICAL: 2,
    }


def test_default_passes_clean_report() -> None:
    report = make_report(issues=[], score=100)
    assert evaluate_gate(report, Thresholds()) is True


@pytest.mark.parametrize(
    ("severity", "fail_on", "expected"),
    [
        (Severity.CRITICAL, "critical", False),
        (Severity.CRITICAL, "major", False),
        (Severity.CRITICAL, "minor", False),
        (Severity.CRITICAL, "never", True),
        (Severity.MAJOR, "critical", True),
        (Severity.MAJOR, "major", False),
        (Severity.MAJOR, "minor", False),
        (Severity.MAJOR, "never", True),
        (Severity.MINOR, "critical", True),
        (Severity.MINOR, "major", True),
        (Severity.MINOR, "minor", False),
        (Severity.MINOR, "never", True),
    ],
)
def test_fail_on_thresholds(
    severity: Severity, fail_on: str, expected: bool
) -> None:
    report = make_report(issues=[make_issue(severity, Status.CONFIRMED)], score=100)
    assert evaluate_gate(report, Thresholds(fail_on=fail_on)) is expected


def test_unverified_ignored_unless_flag() -> None:
    report = make_report(
        issues=[make_issue(Severity.CRITICAL, Status.UNVERIFIED)], score=100
    )
    assert evaluate_gate(report, Thresholds()) is True
    assert evaluate_gate(report, Thresholds(fail_on_unverified=True)) is False
    assert (
        evaluate_gate(
            report, Thresholds(fail_on="never", fail_on_unverified=True)
        )
        is False
    )


def test_fail_under_boundary() -> None:
    report = make_report(issues=[], score=80)
    assert evaluate_gate(report, Thresholds(fail_under=80)) is True
    assert evaluate_gate(report, Thresholds(fail_under=81)) is False
    assert evaluate_gate(report, Thresholds(fail_under=None)) is True


def test_unverified_penalty_does_not_fail_by_itself() -> None:
    report = make_report(
        issues=[make_issue(Severity.CRITICAL, Status.UNVERIFIED)], score=95
    )
    assert evaluate_gate(report, Thresholds()) is True


def test_judge_all_failed() -> None:
    failed = make_report(
        judge=JudgeMeta(enabled=True, pairs_judged=0, pairs_failed=2)
    )
    assert judge_all_failed(failed) is True

    judged = make_report(
        judge=JudgeMeta(enabled=True, pairs_judged=1, pairs_failed=2)
    )
    assert judge_all_failed(judged) is False

    disabled = make_report(
        judge=JudgeMeta(enabled=False, pairs_judged=0, pairs_failed=2)
    )
    assert judge_all_failed(disabled) is False


def test_invalid_fail_on_raises_value_error() -> None:
    report = make_report(issues=[], score=100)
    with pytest.raises(ValueError):
        evaluate_gate(report, Thresholds(fail_on="bogus"))
    with pytest.raises(ValueError):
        gate_failure_reasons(report, Thresholds(fail_on="bogus"))


def test_gate_failure_reasons_lists_each_trigger() -> None:
    report = make_report(
        issues=[
            make_issue(Severity.CRITICAL, Status.CONFIRMED),
            make_issue(Severity.MINOR, Status.CONFIRMED),
            make_issue(Severity.MAJOR, Status.UNVERIFIED),
        ],
        score=60,
    )
    reasons = gate_failure_reasons(
        report,
        Thresholds(fail_under=80, fail_on="critical", fail_on_unverified=True),
    )
    assert len(reasons) == 3
    assert any("1 个待复核" in reason for reason in reasons)
    assert any("1 个不低于 critical" in reason for reason in reasons)
    assert any("60" in reason and "fail_under=80" in reason for reason in reasons)


def test_gate_failure_reasons_only_counts_issues_at_or_above_threshold() -> None:
    report = make_report(issues=[make_issue(Severity.MINOR, Status.CONFIRMED)], score=100)
    assert gate_failure_reasons(report, Thresholds(fail_on="major")) == []
    reasons = gate_failure_reasons(report, Thresholds(fail_on="minor"))
    assert len(reasons) == 1
    assert "1 个不低于 minor" in reasons[0]


def test_gate_failure_reasons_empty_when_passing() -> None:
    report = make_report(issues=[], score=100)
    assert gate_failure_reasons(report, Thresholds(fail_under=80)) == []
    assert gate_failure_reasons(report, Thresholds(fail_under=101)) == [
        "健康分 100 低于 fail_under=101"
    ]


def test_empty_source_fails_gate_by_default() -> None:
    report = make_report(issues=[], score=100, documents=0)
    reasons = gate_failure_reasons(report, Thresholds())
    assert any("未发现任何文档" in reason and "fail_on_empty" in reason for reason in reasons)
    assert evaluate_gate(report, Thresholds()) is False
    assert evaluate_gate(report, Thresholds(fail_on_empty=False)) is True
    assert gate_failure_reasons(report, Thresholds(fail_on_empty=False)) == []
