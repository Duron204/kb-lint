"""重复类确定性规则。

- ``KB-DUP-001``：归一化文本完全相同的块（归一化长度 ≥ ``min_duplicate_chars``），
  每个重复组一条 issue，``chunk_ids`` 为全组成员。
- ``KB-DUP-002``：近重复块对，块级 2-gram Jaccard ≥ ``near_duplicate_threshold``
  且不是精确重复（归一化文本不同），每对一条 issue。
- ``KB-DUP-003``：重复 / 近重复文档（文档级），归一化全文相同或 2-gram Jaccard
  ≥ 0.8；归一化全文短于 ``min_duplicate_chars`` 的文档不参与配对。
"""

from __future__ import annotations

from kblint.models import Chunk, Document, Issue, Severity
from kblint.rules.base import RuleContext, RuleSpec, make_issue
from kblint.textutil import normalize_text, shingles

RULE_EXACT_DUPLICATE_CHUNKS = "KB-DUP-001"
RULE_NEAR_DUPLICATE_CHUNKS = "KB-DUP-002"
RULE_DUPLICATE_DOCUMENTS = "KB-DUP-003"

DOC_NEAR_DUPLICATE_THRESHOLD = 0.8
# 单个大文件里大量重复段落会产生数十万对近重复；限制单次规则最多输出的
# KB-DUP-002 条数，避免报告 / HTML / SARIF 体积爆炸。
NEAR_DUPLICATE_MAX_ISSUES = 200


def rule_exact_duplicate_chunks(ctx: RuleContext) -> list[Issue]:
    """KB-DUP-001：按归一化文本分组，组内 ≥ 2 块且长度达到下限时报一条。"""
    min_chars = ctx.options.min_duplicate_chars
    groups: dict[str, list[Chunk]] = {}
    for chunk in ctx.chunks:
        normalized = normalize_text(chunk.text)
        if len(normalized) < min_chars:
            continue
        groups.setdefault(normalized, []).append(chunk)

    issues: list[Issue] = []
    for group in groups.values():
        if len(group) < 2:
            continue
        issues.append(
            make_issue(
                ctx,
                RULE_EXACT_DUPLICATE_CHUNKS,
                "duplicate",
                Severity.MAJOR,
                f"发现 {len(group)} 个完全重复的文本块",
                chunk_ids=[chunk.id for chunk in group],
                suggestion="保留一份，删除其余重复文本块；多处需要时改为引用同一来源",
                action="delete",
                evidence={"count": len(group)},
            )
        )
    return issues


def _near_duplicate_pairs(ctx: RuleContext) -> list[tuple[int, int, float]]:
    """返回所有近重复块下标对 ``(i, j, similarity)``（``i < j``，按 ``(i, j)`` 升序）。

    剪枝策略：按 shingle 集合大小升序处理，对集合做前缀过滤（prefix filtering）。
    若 ``jaccard(A, B) >= t``（记 ``a = |A| <= b = |B|``），则交集大小
    ``c >= t(a+b)/(1+t)``，因此：

    - 作为被查询方的较小集合 A：``c >= 2t/(1+t)*a``，前缀长度取
      ``a - ceil(2t/(1+t)*a) + 1``；
    - 作为查询方的较大集合 B：由长度过滤 ``a >= t*b`` 得 ``c >= t*b``，
      前缀长度取 ``b - ceil(t*b) + 1``。

    两个集合按 shingle 的全局出现频次升序排列后，上述前缀必有公共元素：取交集中
    全局顺序最小者 x，它在各集合中的位置不超过 ``|S| - c + 1``，故落在前缀内。
    只对前缀倒排索引命中的候选对做长度比过滤与精确 Jaccard 计算，避免 O(n²) 全量比较；
    仍可能漏掉的只有阈值 <= 0 时 Jaccard 恰为 0 的退化情形。

    阈值以 float 的精确有理数 ``num/den`` 参与整数运算，前缀下界与长度比过滤都采用
    向下取整再留 1 的余量（``alpha = floor(...) - 1``、``small + 1``），即使
    ``score >= threshold`` 的判定受浮点除法舍入影响，候选集合仍是 naive 判定的严格超集。
    """
    threshold = ctx.options.near_duplicate_threshold
    chunks = ctx.chunks
    n = len(chunks)
    if n < 2 or threshold > 1.0:
        return []
    num, den = float(threshold).as_integer_ratio()

    normalized: list[str] = []
    shingle_sets: list[set[str]] = []
    token_freq: dict[str, int] = {}
    for chunk in chunks:
        normalized.append(normalize_text(chunk.text))
        token_set = shingles(chunk.text)
        shingle_sets.append(token_set)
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
        # 查询方（较大集合）保守下界：floor(t * size) - 1
        query_alpha = (num * size) // den - 1 if num > 0 else 0
        query_len = max(1, min(size, size - max(0, query_alpha) + 1))
        for token in ordered[:query_len]:
            posting = index.get(token)
            if posting is None:
                continue
            for i in posting:
                if seen[i] != stamp:
                    seen[i] = stamp
                    candidates.append((i, j) if i < j else (j, i))
        # 索引方（较小集合）保守下界：floor(2t/(1+t) * size) - 1
        index_alpha = (2 * num * size) // (num + den) - 1 if num > 0 else 0
        index_len = max(1, min(size, size - max(0, index_alpha) + 1))
        for token in ordered[:index_len]:
            index.setdefault(token, []).append(j)

    candidates.sort()
    results: list[tuple[int, int, float]] = []
    for i, j in candidates:
        if normalized[i] == normalized[j]:
            continue
        set_a = shingle_sets[i]
        set_b = shingle_sets[j]
        size_a = len(set_a)
        size_b = len(set_b)
        small, large = (size_a, size_b) if size_a <= size_b else (size_b, size_a)
        if (small + 1) * den < num * large:
            continue
        overlap = len(set_a & set_b)
        union = size_a + size_b - overlap
        if union == 0:
            continue
        score = overlap / union
        if score >= threshold:
            results.append((i, j, score))
            if len(results) >= NEAR_DUPLICATE_MAX_ISSUES:
                break
    return results


def rule_near_duplicate_chunks(ctx: RuleContext) -> list[Issue]:
    """KB-DUP-002：跨全库（含同文档内）的近重复块对，每对一条 issue（上限 200 条）。"""
    issues: list[Issue] = []
    for i, j, score in _near_duplicate_pairs(ctx):
        a = ctx.chunks[i]
        b = ctx.chunks[j]
        issues.append(
            make_issue(
                ctx,
                RULE_NEAR_DUPLICATE_CHUNKS,
                "duplicate",
                Severity.MAJOR,
                f"发现一对高度相似的文本块（相似度 {score:.2f}）",
                chunk_ids=[a.id, b.id],
                suggestion="确认是否为重复内容：若是则保留一份并删除另一块，否则补充差异说明后重新入库",
                action="delete",
                evidence={"similarity": round(score, 3)},
            )
        )
    return issues


def rule_duplicate_documents(ctx: RuleContext) -> list[Issue]:
    """KB-DUP-003：归一化全文相同或 Jaccard ≥ 0.8 的文档对，每对一条文档级 issue。"""
    min_chars = ctx.options.min_duplicate_chars
    ratio_num, ratio_den = float(DOC_NEAR_DUPLICATE_THRESHOLD).as_integer_ratio()
    docs: list[tuple[Document, str, set[str]]] = []
    for doc in ctx.documents:
        normalized = normalize_text(doc.text)
        if len(normalized) < min_chars:
            continue
        docs.append((doc, normalized, shingles(doc.text)))

    issues: list[Issue] = []
    for i in range(len(docs)):
        doc_a, norm_a, set_a = docs[i]
        for j in range(i + 1, len(docs)):
            doc_b, norm_b, set_b = docs[j]
            if not set_a or not set_b:
                continue
            if norm_a == norm_b:
                score = 1.0
                label = "内容完全重复"
            else:
                size_a = len(set_a)
                size_b = len(set_b)
                small, large = (size_a, size_b) if size_a <= size_b else (size_b, size_a)
                if (small + 1) * ratio_den < ratio_num * large:
                    continue
                overlap = len(set_a & set_b)
                union = size_a + size_b - overlap
                if union == 0:
                    continue
                score = overlap / union
                if score < DOC_NEAR_DUPLICATE_THRESHOLD:
                    continue
                label = f"内容高度相似（相似度 {score:.2f}）"
            other = doc_b.title or doc_b.id
            issues.append(
                make_issue(
                    ctx,
                    RULE_DUPLICATE_DOCUMENTS,
                    "duplicate",
                    Severity.MAJOR,
                    f"文档与《{other}》{label}",
                    document_id=doc_a.id,
                    document_title=doc_a.title,
                    suggestion="保留一份，删除其余重复文档；若内容各有用途，请合并并注明差异后重新入库",
                    action="delete",
                    evidence={"document_ids": [doc_a.id, doc_b.id], "similarity": round(score, 3)},
                )
            )
    return issues


DUPLICATE_RULES: list[RuleSpec] = [
    RuleSpec(RULE_EXACT_DUPLICATE_CHUNKS, "duplicate", Severity.MAJOR, rule_exact_duplicate_chunks),
    RuleSpec(RULE_NEAR_DUPLICATE_CHUNKS, "duplicate", Severity.MAJOR, rule_near_duplicate_chunks),
    RuleSpec(RULE_DUPLICATE_DOCUMENTS, "duplicate", Severity.MAJOR, rule_duplicate_documents),
]
