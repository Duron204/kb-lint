"""文本比较工具：归一化、字符 n-gram（shingles）与 Jaccard 相似度。"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_text(s: str) -> str:
    """归一化文本以便比较：NFKC 统一全半角标点、转小写、去除所有空白。"""
    normalized = unicodedata.normalize("NFKC", s).lower()
    return _WHITESPACE_RE.sub("", normalized)


def shingles(s: str, n: int = 2) -> set[str]:
    """返回规范化文本的字符 n-gram 集合（空白、大小写、全半角不敏感）。"""
    if n <= 0:
        raise ValueError("n must be positive")
    normalized = normalize_text(s)
    if not normalized:
        return set()
    if len(normalized) < n:
        return {normalized}
    return {normalized[i : i + n] for i in range(len(normalized) - n + 1)}


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    """两个 shingle 集合的 Jaccard 相似度；并集为空时返回 0.0。"""
    set_a = set(a)
    set_b = set(b)
    union = set_a | set_b
    if not union:
        return 0.0
    return len(set_a & set_b) / len(union)
