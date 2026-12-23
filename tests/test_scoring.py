"""计分模块测试：严重度权重、分类上限、待复核上限与取整行为。"""

import pytest

from kblint.config import RuleOptions
from kblint.models import CATEGORIES, Issue, Severity, Status
from kblint.scoring import SEVERITY_POINTS, ScoringResult, score_issues


def make_issue(
    *,
    category: str = "duplicate",
    severity: Severity = Severity.MAJOR,
    status: Status = Status.CONFIRMED,
    rule_id: str = "KB-TEST-001",
) -> Issue:
    """构造计分测试用的最小 Issue。"""
    return Issue(
        id="",
        rule_id=rule_id,
        category=category,
        severity=severity,
        status=status,
        message="测试问题",
    )


def test_clean_kb_scores_100():
    result = score_issues([], chunks=10, options=RuleOptions())
    assert isinstance(result, ScoringResult)
    assert result.score == 100
    assert result.confirmed_penalty == 0.0
    assert result.unverified_penalty == 0.0
    assert list(result.category_scores) == CATEGORIES
    assert len(result.category_scores) == 7
    assert all(value == 100 for value in result.category_scores.values())


def test_confirmed_issue_lowers_score_and_category():
    issue = make_issue(category="conflict", severity=Severity.CRITICAL)
    result = score_issues([issue], chunks=10)
    # critical=12：12 / 10 * 20 = 24.0
    assert result.confirmed_penalty == pytest.approx(24.0)
    assert result.unverified_penalty == 0.0
    assert result.confirmed_penalty > 0
    assert result.score == 76
    assert result.score < 100
    assert result.category_scores["conflict"] == 76
    for category in CATEGORIES:
        if category != "conflict":
            assert result.category_scores[category] == 100


def test_unverified_penalty_capped_at_10():
    issues = [make_issue(status=Status.UNVERIFIED) for _ in range(50)]
    result = score_issues(issues, chunks=10)
    assert result.unverified_penalty == 10.0
    assert result.confirmed_penalty == 0.0
    assert result.score == 90
    assert all(value == 100 for value in result.category_scores.values())


def test_unverified_penalty_is_linear_below_cap():
    issues = [make_issue(status=Status.UNVERIFIED) for _ in range(3)]
    result = score_issues(issues, chunks=5)
    assert result.unverified_penalty == 3.0
    assert result.confirmed_penalty == 0.0
    assert result.score == 97


def test_score_not_negative():
    issues = [
        make_issue(category=category, severity=Severity.CRITICAL)
        for category in CATEGORIES
        for _ in range(20)
    ]
    result = score_issues(issues, chunks=1)
    assert result.score >= 0
    assert result.score == 0
    assert result.confirmed_penalty == pytest.approx(40.0 * len(CATEGORIES))
    assert all(value == 60 for value in result.category_scores.values())


def test_category_penalty_capped_at_40_points():
    issues = [make_issue(category="noise", severity=Severity.CRITICAL) for _ in range(100)]
    result = score_issues(issues, chunks=10)
    assert result.category_scores["noise"] == 60
    assert result.confirmed_penalty == 40.0
    assert result.score == 60
    for category in CATEGORIES:
        if category != "noise":
            assert result.category_scores[category] == 100


def test_penalty_scales_with_severity_and_chunks():
    issues = [
        make_issue(category="stale", severity=Severity.MAJOR),
        make_issue(category="stale", severity=Severity.MINOR),
        make_issue(category="noise", severity=Severity.MINOR),
    ]
    result = score_issues(issues, chunks=10)
    # stale: (4 + 1) / 10 * 20 = 10；noise: 1 / 10 * 20 = 2
    assert result.confirmed_penalty == pytest.approx(12.0)
    assert result.category_scores["stale"] == 90
    assert result.category_scores["noise"] == 98
    assert result.score == 88


def test_dismissed_issues_are_ignored():
    issues = [
        make_issue(category="conflict", severity=Severity.CRITICAL, status=Status.DISMISSED),
        make_issue(category="conflict", severity=Severity.CRITICAL, status=Status.UNVERIFIED),
    ]
    result = score_issues(issues, chunks=10)
    assert result.confirmed_penalty == 0.0
    assert result.unverified_penalty == 1.0
    assert all(value == 100 for value in result.category_scores.values())
    assert result.score == 99


def test_all_seven_categories_always_present_and_zero_chunks_safe():
    result = score_issues(
        [make_issue(category="duplicate", severity=Severity.MINOR)],
        chunks=0,
    )
    assert list(result.category_scores) == CATEGORIES
    # chunks=0 时以 1 为分母：1 / 1 * 20 = 20
    assert result.confirmed_penalty == pytest.approx(20.0)
    assert result.category_scores["duplicate"] == 80
    assert result.score == 80


def test_rounding_uses_builtin_round():
    # 1 分 / 40 块 * 20 = 0.5；100 - 0.5 = 99.5，round(99.5) == 100（不是向下取整的 99）
    small = score_issues(
        [make_issue(category="metadata", severity=Severity.MINOR)],
        chunks=40,
    )
    assert small.confirmed_penalty == pytest.approx(0.5)
    assert small.category_scores["metadata"] == 100
    assert small.score == 100

    # 3 分 / 40 块 * 20 = 1.5；100 - 1.5 = 98.5，Python 内置 round(98.5) == 98（银行家舍入）
    half = score_issues(
        [make_issue(category="metadata", severity=Severity.MINOR) for _ in range(3)],
        chunks=40,
    )
    assert half.confirmed_penalty == pytest.approx(1.5)
    assert half.category_scores["metadata"] == 98
    assert half.score == 98


def test_severity_points_values():
    assert SEVERITY_POINTS == {"critical": 12.0, "major": 4.0, "minor": 1.0}
