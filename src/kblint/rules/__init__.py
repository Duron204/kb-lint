"""规则注册表：按执行与展示顺序汇总各规则模块的 ``RuleSpec``。

后续任务新增规则模块时，导入其注册列表并追加到 ``ALL_RULES``（重复规则在最前）。
"""

from __future__ import annotations

from kblint.rules.base import RuleContext, RuleSpec, make_issue, run_deterministic_rules
from kblint.rules.chunking import CHUNKING_RULES
from kblint.rules.duplicate import DUPLICATE_RULES
from kblint.rules.metadata import METADATA_RULES
from kblint.rules.noise import NOISE_RULES
from kblint.rules.sensitive import SENSITIVE_RULES
from kblint.rules.stale import STALE_RULES

ALL_RULES: list[RuleSpec] = [
    *DUPLICATE_RULES,
    *STALE_RULES,
    *CHUNKING_RULES,
    *NOISE_RULES,
    *METADATA_RULES,
    *SENSITIVE_RULES,
]

__all__ = [
    "ALL_RULES",
    "RuleContext",
    "RuleSpec",
    "make_issue",
    "run_deterministic_rules",
]
