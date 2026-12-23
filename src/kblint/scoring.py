"""健康分计算：按严重度与块数密度扣分，分类分封顶 40，待复核惩罚封顶 10。

默认公式（见设计规格 §7.4）：

- ``SEVERITY_POINTS``：``critical=12``、``major=4``、``minor=1``；
- 每个分类（固定 7 类）仅统计 ``confirmed`` issue：
  ``confirmed_penalty_cat = min(40.0, sum(points) / max(chunks, 1) * 20)``，
  ``category_scores[cat] = max(0, round(100 - confirmed_penalty_cat))``；
- ``unverified_penalty = min(10.0, 1.0 * n_unverified)``；
- ``confirmed_penalty = Σ confirmed_penalty_cat``；
- ``score = max(0, round(100 - confirmed_penalty - unverified_penalty))``；
- ``dismissed`` issue 不计入任何扣分。
"""

from __future__ import annotations

from dataclasses import dataclass

from kblint.config import RuleOptions
from kblint.models import CATEGORIES, Issue, Status

SEVERITY_POINTS: dict[str, float] = {"critical": 12.0, "major": 4.0, "minor": 1.0}
CATEGORY_PENALTY_CAP = 40.0
UNVERIFIED_PENALTY_CAP = 10.0
UNVERIFIED_PENALTY_PER_ISSUE = 1.0
DENSITY_FACTOR = 20.0


@dataclass(frozen=True)
class ScoringResult:
    """计分结果：总分、分项扣分与各分类得分（7 个 key 总是存在）。"""

    score: int
    confirmed_penalty: float
    unverified_penalty: float
    category_scores: dict[str, int]


def score_issues(
    issues: list[Issue],
    chunks: int,
    options: RuleOptions | None = None,
) -> ScoringResult:
    """按默认权重计算健康分。

    ``options`` 预留用于以后标定权重，目前不参与计算。只有 ``confirmed``
    issue 产生分类扣分，只有 ``unverified`` issue 产生待复核扣分，``dismissed``
    一律忽略；分类扣分与总待复核扣分分别设有上限，总分不会低于 0。
    """
    del options
    n_unverified = sum(1 for issue in issues if issue.status == Status.UNVERIFIED)
    unverified_penalty = min(
        UNVERIFIED_PENALTY_CAP,
        UNVERIFIED_PENALTY_PER_ISSUE * n_unverified,
    )

    points_by_category: dict[str, float] = {category: 0.0 for category in CATEGORIES}
    for issue in issues:
        if issue.status != Status.CONFIRMED:
            continue
        if issue.category not in points_by_category:
            continue
        points_by_category[issue.category] += SEVERITY_POINTS[issue.severity.value]

    denominator = max(chunks, 1)
    confirmed_penalty = 0.0
    category_scores: dict[str, int] = {}
    for category in CATEGORIES:
        penalty = min(
            CATEGORY_PENALTY_CAP,
            points_by_category[category] / denominator * DENSITY_FACTOR,
        )
        confirmed_penalty += penalty
        category_scores[category] = max(0, round(100 - penalty))

    score = max(0, round(100 - confirmed_penalty - unverified_penalty))
    return ScoringResult(
        score=score,
        confirmed_penalty=confirmed_penalty,
        unverified_penalty=unverified_penalty,
        category_scores=category_scores,
    )
