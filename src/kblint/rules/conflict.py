"""矛盾候选（``KB-CON-001`` 的待判定候选）与同义重复候选抽取。

这两个函数不是确定性规则（不注册到 ``ALL_RULES``），只产出交给判官
（judge）进一步确认的候选对：

- ``find_conflict_candidates``：按 ``。；;\\n`` 切句，抽取含“数字+量词”或日期
  的句子作为数值陈述；把句中的数字串替换为 ``#`` 得到骨架，跨 chunk 的骨架
  2-gram Jaccard ≥ 0.5 且数值不同 → 一对矛盾候选。同一对 chunk 只保留相似度
  最高的一句配对。
- ``find_paraphrase_candidates``：跨 chunk 的整块 2-gram Jaccard 落在
  ``[paraphrase_min_similarity, near_duplicate_threshold)`` → 一对同义重复候选。

两个函数均为纯函数：不做 I/O、不调用 LLM、不修改输入，输出按 ``similarity`` 降序。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from typing import NamedTuple

from kblint.config import RuleOptions
from kblint.models import Candidate, Chunk, Document
from kblint.textutil import jaccard, normalize_text, shingles

_SENTENCE_SPLIT_RE = re.compile(r"[。；;\n]")
# 金额 / 数量：支持千分位（1,000）与小数（1.5）；单位保持原样参与骨架。
_NUMBER_UNIT_RE = re.compile(
    r"(?P<value>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*"
    r"(?:元|万元|%|％|天|个?工作日|个月|年|小时|分钟|次|人)"
)
# 完整日期：2024年3月1日 / 2024 年 3 月 1 日 / 2024-03-01 / 2024/3/1。
_DATE_RE = re.compile(
    r"(?P<value>"
    r"(?:19|20)\d{2}\s*年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?"
    r"|(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}"
    r")"
)

CONFLICT_SKELETON_MIN_SIMILARITY = 0.5
PARAPHRASE_SNIPPET_CHARS = 200


class _Token(NamedTuple):
    start: int
    end: int
    value: str


class _Statement(NamedTuple):
    sentence: str
    values: tuple[str, ...]
    skeleton_shingles: set[str]


def _flatten_chunks(documents: list[Document]) -> list[Chunk]:
    """按文档、块顺序展平所有 chunk。"""
    return [chunk for document in documents for chunk in document.chunks]


def _split_sentences(text: str) -> list[str]:
    """按 ``。；;`` 与换行切句，去除首尾空白并跳过空句。"""
    return [part.strip() for part in _SENTENCE_SPLIT_RE.split(text) if part.strip()]


def _normalize_number(raw: str) -> str:
    """把数字规范化为可比较的十进制字符串（去千分位、去尾零；350.00 == 350）。"""
    cleaned = raw.replace(",", "")
    try:
        value = Decimal(cleaned).normalize()
    except InvalidOperation:
        return cleaned
    text = format(value, "f")
    return "0" if text in ("-0", "") else text


def _normalize_date(raw: str) -> str:
    """把中文或斜杠/连字符日期规范化为 YYYY-MM-DD（缺日时 YYYY-MM）。"""
    numbers = [int(part) for part in re.findall(r"\d+", raw)]
    if len(numbers) >= 3:
        return f"{numbers[0]:04d}-{numbers[1]:02d}-{numbers[2]:02d}"
    if len(numbers) == 2:
        return f"{numbers[0]:04d}-{numbers[1]:02d}"
    return raw.strip()


def _extract_tokens(sentence: str) -> list[_Token]:
    """抽取句中的全部数值 / 日期 token（按出现顺序，日期优先于数字+单位）。"""
    tokens: list[_Token] = []
    date_spans: list[tuple[int, int]] = []
    for match in _DATE_RE.finditer(sentence):
        date_spans.append(match.span())
        tokens.append(
            _Token(
                start=match.start(),
                end=match.end(),
                value=_normalize_date(match.group("value")),
            )
        )

    def overlaps_date(start: int, end: int) -> bool:
        return any(start < date_end and date_start < end for date_start, date_end in date_spans)

    for match in _NUMBER_UNIT_RE.finditer(sentence):
        start, end = match.span("value")
        if overlaps_date(match.start(), match.end()):
            continue
        tokens.append(
            _Token(
                start=start,
                end=end,
                value=_normalize_number(match.group("value")),
            )
        )
    tokens.sort(key=lambda token: (token.start, token.end))
    return tokens


def _skeleton_shingles(sentence: str, tokens: list[_Token]) -> set[str]:
    """把句中的数值 token 替换为 ``#``，归一化后取 2-gram 集合。"""
    parts: list[str] = []
    cursor = 0
    for token in tokens:
        parts.append(sentence[cursor : token.start])
        parts.append("#")
        cursor = token.end
    parts.append(sentence[cursor:])
    return shingles(normalize_text("".join(parts)))


def _extract_statements(text: str) -> list[_Statement]:
    """抽取 chunk 文本中所有数值陈述句（保持出现顺序）。"""
    statements: list[_Statement] = []
    for sentence in _split_sentences(text):
        tokens = _extract_tokens(sentence)
        if not tokens:
            continue
        statements.append(
            _Statement(
                sentence=sentence,
                values=tuple(token.value for token in tokens),
                skeleton_shingles=_skeleton_shingles(sentence, tokens),
            )
        )
    return statements


def find_conflict_candidates(documents: list[Document], options: RuleOptions) -> list[Candidate]:
    """抽取疑似矛盾候选对（``kind="conflict"``，KB-CON-001 的待判定候选）。

    仅配对来自不同 chunk（``a_chunk_id != b_chunk_id``，允许同文档不同块）的
    数值陈述句；句内全部数值 / 日期 token 组成元组比较，骨架 2-gram Jaccard ≥ 0.5
    且数值元组不同才成为候选。用带前缀过滤的骨架索引找候选语句对（避免全量
    O(n²) 比较）；同一对 chunk 只保留相似度最高的一对句子（并列取先出现者）。
    输出按 ``similarity`` 降序，并列时按 chunk 在输入中的展开顺序排列。
    """
    del options  # 阈值固定在 CONFLICT_SKELETON_MIN_SIMILARITY，保留参数以统一接口
    chunks = _flatten_chunks(documents)
    statements_by_chunk = [_extract_statements(chunk.text) for chunk in chunks]

    flat: list[tuple[int, _Statement]] = [
        (chunk_index, statement)
        for chunk_index, statements in enumerate(statements_by_chunk)
        for statement in statements
    ]
    if len(flat) < 2:
        return []
    shingle_sets = [statement.skeleton_shingles for _, statement in flat]
    best_by_pair: dict[tuple[int, int], tuple[float, int, _Statement, _Statement]] = {}
    for i, j in _candidate_pairs(shingle_sets, CONFLICT_SKELETON_MIN_SIMILARITY):
        chunk_i, left = flat[i]
        chunk_j, right = flat[j]
        if chunk_i == chunk_j or chunks[chunk_i].id == chunks[chunk_j].id:
            continue
        if left.values == right.values:
            continue
        score = jaccard(left.skeleton_shingles, right.skeleton_shingles)
        if score < CONFLICT_SKELETON_MIN_SIMILARITY:
            continue
        pair_key = (chunk_i, chunk_j)
        previous = best_by_pair.get(pair_key)
        if previous is None or score > previous[0]:
            best_by_pair[pair_key] = (score, len(best_by_pair), left, right)

    scored: list[tuple[int, int, Candidate]] = []
    for (chunk_i, chunk_j), (score, _, left, right) in best_by_pair.items():
        chunk_a = chunks[chunk_i]
        chunk_b = chunks[chunk_j]
        scored.append(
            (
                chunk_i,
                chunk_j,
                Candidate(
                    kind="conflict",
                    a_chunk_id=chunk_a.id,
                    b_chunk_id=chunk_b.id,
                    a_snippet=left.sentence,
                    b_snippet=right.sentence,
                    a_value=", ".join(left.values),
                    b_value=", ".join(right.values),
                    similarity=round(score, 3),
                    involves_amount_or_date=True,
                ),
            )
        )

    scored.sort(key=lambda item: (-item[2].similarity, item[0], item[1]))
    return [candidate for _, _, candidate in scored]


def _candidate_pairs(shingle_sets: list[set[str]], threshold: float) -> Iterator[tuple[int, int]]:
    """生成所有 Jaccard ≥ ``threshold`` 的 chunk 下标对的保守超集（``i < j``）。

    采用基于 shingle 全局词频排序的前缀过滤（prefix filtering），避免对数千个
    chunk 做 O(n²) 全量比较。设 ``|A| = a <= b = |B|``、交集大小 ``c``，若
    ``J(A, B) >= t``，则：

    - 长度过滤：``c >= t * b``，故 ``a >= t * b``（允许的判定一律留 1 余量）；
    - 较小集合 A（作为索引方）：``c >= 2t/(1+t) * a``，前缀长度取
      ``a - ceil(...) + 1``；
    - 较大集合 B（作为查询方）：``c >= t * b``，前缀长度取 ``b - ceil(...) + 1``。

    阈值以 float 的精确有理数 ``num/den`` 参与整数运算，前缀下界与长度比过滤都
    向下取整再多留 1 的余量，因此即使边界判定受浮点除法舍入影响，返回的候选对
    仍是精确实算结果的严格超集。``threshold <= 0`` 时退化为全量配对（Jaccard 为
    0 的空集合对也属于候选）。
    """
    n = len(shingle_sets)
    if threshold <= 0.0:
        for i in range(n):
            for j in range(i + 1, n):
                yield i, j
        return
    if threshold > 1.0:
        return
    num, den = float(threshold).as_integer_ratio()

    token_freq: dict[str, int] = {}
    for token_set in shingle_sets:
        for token in token_set:
            token_freq[token] = token_freq.get(token, 0) + 1

    def order_key(token: str) -> tuple[int, str]:
        return (token_freq[token], token)

    # 按集合大小升序处理，保证倒排索引中的集合不大于当前查询集合
    order = sorted(range(n), key=lambda idx: (len(shingle_sets[idx]), idx))
    index: dict[str, list[int]] = {}
    candidates: list[tuple[int, int]] = []
    seen = [0] * n
    stamp = 0
    for j in order:
        token_set = shingle_sets[j]
        size = len(token_set)
        if size == 0:
            continue
        ordered = sorted(token_set, key=order_key)
        stamp += 1
        # 查询方（较大集合）保守前缀长度：floor(t * size) - 1 作为可容忍交集下界
        query_alpha = (num * size) // den - 1
        query_len = max(1, min(size, size - max(0, query_alpha) + 1))
        for token in ordered[:query_len]:
            posting = index.get(token)
            if posting is None:
                continue
            for i in posting:
                if seen[i] != stamp:
                    seen[i] = stamp
                    candidates.append((i, j) if i < j else (j, i))
        # 索引方（较小集合）保守前缀长度：floor(2t/(1+t) * size) - 1
        index_alpha = (2 * num * size) // (num + den) - 1
        index_len = max(1, min(size, size - max(0, index_alpha) + 1))
        for token in ordered[:index_len]:
            index.setdefault(token, []).append(j)

    candidates.sort()
    for i, j in candidates:
        size_i = len(shingle_sets[i])
        size_j = len(shingle_sets[j])
        small, large = (size_i, size_j) if size_i <= size_j else (size_j, size_i)
        if (small + 1) * den < num * large:
            continue
        yield i, j


def find_paraphrase_candidates(documents: list[Document], options: RuleOptions) -> list[Candidate]:
    """抽取同义重复候选对（``kind="paraphrase"``）。

    对展开顺序中前块为 ``a``、后块为 ``b`` 且 ``a.id != b.id`` 的 chunk 对，
    整块归一化 2-gram Jaccard 满足
    ``paraphrase_min_similarity <= score < near_duplicate_threshold`` 时输出候选；
    snippet 截取各自原文前 200 字。输出按 ``similarity`` 降序，并列时按 chunk
    展开顺序排列。
    """
    chunks = _flatten_chunks(documents)
    if len(chunks) < 2:
        return []
    min_similarity = float(options.paraphrase_min_similarity)
    max_similarity = float(options.near_duplicate_threshold)
    if min_similarity >= max_similarity:
        return []

    shingle_sets = [shingles(chunk.text) for chunk in chunks]
    matches: list[tuple[int, int, float]] = []
    for i, j in _candidate_pairs(shingle_sets, min_similarity):
        if chunks[i].id == chunks[j].id:
            continue
        set_a = shingle_sets[i]
        set_b = shingle_sets[j]
        size_a = len(set_a)
        size_b = len(set_b)
        overlap = len(set_a & set_b)
        union = size_a + size_b - overlap
        score = overlap / union if union else 0.0
        if min_similarity <= score < max_similarity:
            matches.append((i, j, round(score, 3)))

    matches.sort(key=lambda item: (-item[2], item[0], item[1]))
    return [
        Candidate(
            kind="paraphrase",
            a_chunk_id=chunks[i].id,
            b_chunk_id=chunks[j].id,
            a_snippet=chunks[i].text[:PARAPHRASE_SNIPPET_CHARS],
            b_snippet=chunks[j].text[:PARAPHRASE_SNIPPET_CHARS],
            similarity=similarity,
            involves_amount_or_date=False,
        )
        for i, j, similarity in matches
    ]
