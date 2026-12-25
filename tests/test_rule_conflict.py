"""KB-CON-001 矛盾候选与同义重复候选抽取函数的测试。"""

import random
import time

import pytest
from helpers import make_doc

from kblint.config import RuleOptions
from kblint.models import Candidate
from kblint.rules.conflict import find_conflict_candidates, find_paraphrase_candidates
from kblint.textutil import jaccard, shingles


def conflicts(docs, options=None):
    return find_conflict_candidates(docs, options or RuleOptions())


def paraphrases(docs, options=None):
    return find_paraphrase_candidates(docs, options or RuleOptions())


def _pair_with_exact_jaccard(size, shared, offset):
    """构造两个 shingle 集合大小均为 size、交集大小 shared 的不同文本（Jaccard = shared/(2*size-shared)）。"""
    chars = [chr(0x3400 + offset + i) for i in range(size + 1)]
    extra = [chr(0x3400 + offset + 500 + i) for i in range(size - shared)]
    return "".join(chars), "".join(chars[: shared + 1] + extra)


def _naive_paraphrase(docs, options):
    chunks = [chunk for doc in docs for chunk in doc.chunks]
    items = []
    for i in range(len(chunks)):
        for j in range(i + 1, len(chunks)):
            if chunks[i].id == chunks[j].id:
                continue
            score = jaccard(shingles(chunks[i].text), shingles(chunks[j].text))
            if options.paraphrase_min_similarity <= score < options.near_duplicate_threshold:
                items.append((i, j, round(score, 3)))
    items.sort(key=lambda item: (-item[2], item[0], item[1]))
    return [(chunks[i].id, chunks[j].id, sim) for i, j, sim in items]


def test_amount_conflict_candidate():
    docs = [
        make_doc("a.md", ["住宿报销上限 800 元/晚。"]),
        make_doc("b.md", ["住宿报销上限 1500 元/晚。"]),
    ]
    cands = conflicts(docs)
    assert len(cands) == 1
    candidate = cands[0]
    assert isinstance(candidate, Candidate)
    assert candidate.kind == "conflict"
    assert candidate.a_chunk_id == "a.md#0"
    assert candidate.b_chunk_id == "b.md#0"
    assert candidate.a_value == "800"
    assert candidate.b_value == "1500"
    assert candidate.a_snippet == "住宿报销上限 800 元/晚"
    assert candidate.b_snippet == "住宿报销上限 1500 元/晚"
    assert candidate.similarity == 1.0
    assert candidate.involves_amount_or_date is True


def test_same_value_no_candidate():
    docs = [
        make_doc("a.md", ["住宿报销上限 800 元/晚。"]),
        make_doc("b.md", ["住宿报销上限 800元/晚。"]),
    ]
    assert conflicts(docs) == []


def test_date_conflict_candidate():
    docs = [
        make_doc("a.md", ["申报截止 2024年3月1日"]),
        make_doc("b.md", ["申报截止 2025年3月1日"]),
    ]
    cands = conflicts(docs)
    assert len(cands) == 1
    assert cands[0].kind == "conflict"
    assert cands[0].a_value == "2024-03-01"
    assert cands[0].b_value == "2025-03-01"
    assert cands[0].involves_amount_or_date is True

    spaced = [
        make_doc("a.md", ["申报截止 2024 年 3 月 1 日"]),
        make_doc("b.md", ["申报截止 2025 年 3 月 1 日"]),
    ]
    spaced_cands = conflicts(spaced)
    assert len(spaced_cands) == 1
    assert (spaced_cands[0].a_value, spaced_cands[0].b_value) == (
        "2024-03-01",
        "2025-03-01",
    )


def test_date_day_and_month_differences_are_candidates():
    docs = [
        make_doc("a.md", ["申报截止 2026年10月1日"]),
        make_doc("b.md", ["申报截止 2026年12月1日"]),
    ]
    cands = conflicts(docs)
    assert len(cands) == 1
    assert (cands[0].a_value, cands[0].b_value) == ("2026-10-01", "2026-12-01")


def test_multiple_values_and_thousands_separator_are_candidates():
    docs = [
        make_doc("a.md", ["满 99 元减 10 元。"]),
        make_doc("b.md", ["满 99 元减 20 元。"]),
    ]
    cands = conflicts(docs)
    assert len(cands) == 1
    assert (cands[0].a_value, cands[0].b_value) == ("99, 10", "99, 20")

    thousand = [
        make_doc("a.md", ["报销上限 1,000 元。"]),
        make_doc("b.md", ["报销上限 500 元。"]),
    ]
    cands_thousand = conflicts(thousand)
    assert len(cands_thousand) == 1
    assert (cands_thousand[0].a_value, cands_thousand[0].b_value) == ("1000", "500")

    budget = [
        make_doc("a.md", ["2026 年第一季度预算 100 万元。"]),
        make_doc("b.md", ["2026 年第一季度预算 200 万元。"]),
    ]
    cands_budget = conflicts(budget)
    assert len(cands_budget) == 1
    assert (cands_budget[0].a_value, cands_budget[0].b_value) == ("2026, 100", "2026, 200")


def test_numerically_equal_values_with_different_formatting_not_paired():
    docs = [
        make_doc("a.md", ["住宿补贴 350 元。"]),
        make_doc("b.md", ["住宿补贴 350.00 元。"]),
    ]
    assert conflicts(docs) == []


def test_unrelated_sentences_not_paired():
    docs = [
        make_doc("a.md", ["住宿报销上限 800 元/晚。"]),
        make_doc("b.md", ["年假 30 天。"]),
    ]
    assert conflicts(docs) == []


def test_skeleton_similarity_below_half_not_paired():
    docs = [
        make_doc("a.md", ["住宿报销上限 800 元/晚。"]),
        make_doc("b.md", ["住宿费用报销上限标准为 2000 元/晚。"]),
    ]
    assert conflicts(docs) == []


def test_paraphrase_candidates_range():
    text_a, text_b = _pair_with_exact_jaccard(33, 26, 0)
    assert jaccard(shingles(text_a), shingles(text_b)) == 0.65
    cands = paraphrases([make_doc("a.md", [text_a]), make_doc("b.md", [text_b])])
    assert len(cands) == 1
    candidate = cands[0]
    assert isinstance(candidate, Candidate)
    assert candidate.kind == "paraphrase"
    assert (candidate.a_chunk_id, candidate.b_chunk_id) == ("a.md#0", "b.md#0")
    assert candidate.a_snippet == text_a[:200]
    assert candidate.b_snippet == text_b[:200]
    assert candidate.a_value == "" and candidate.b_value == ""
    assert candidate.involves_amount_or_date is False
    assert candidate.similarity == 0.65

    identical = "这是一段用于测试同义重复候选的完整句子，长度超过二十个字符。"
    assert paraphrases([make_doc("c.md", [identical]), make_doc("d.md", [identical])]) == []

    above_a, above_b = _pair_with_exact_jaccard(63, 56, 1000)
    assert jaccard(shingles(above_a), shingles(above_b)) == 0.8
    assert paraphrases([make_doc("e.md", [above_a]), make_doc("f.md", [above_b])]) == []


@pytest.mark.parametrize("sep", ["。", "；", ";", "\n"])
def test_sentence_split_delimiters(sep):
    docs = [
        make_doc("a.md", [f"前言{sep}报销上限 800 元{sep}无关内容"]),
        make_doc("b.md", [f"前言{sep}报销上限 900 元{sep}其他内容"]),
    ]
    cands = conflicts(docs)
    assert len(cands) == 1
    assert cands[0].a_snippet == "报销上限 800 元"
    assert cands[0].b_snippet == "报销上限 900 元"
    assert (cands[0].a_value, cands[0].b_value) == ("800", "900")


def test_only_best_sentence_pair_per_chunk_pair():
    docs = [
        make_doc("a.md", ["餐费补贴每天 50 元。住宿报销上限 800 元/晚。"]),
        make_doc("b.md", ["餐费补贴每天 60 元，凭票报销。住宿报销上限 1500 元/晚。"]),
    ]
    cands = conflicts(docs)
    assert len(cands) == 1
    assert cands[0].a_snippet == "住宿报销上限 800 元/晚"
    assert cands[0].b_snippet == "住宿报销上限 1500 元/晚"
    assert (cands[0].a_value, cands[0].b_value) == ("800", "1500")
    assert cands[0].similarity == 1.0


def test_equal_similarity_tie_keeps_first_sentence_pair():
    docs = [
        make_doc("a.md", ["住宿报销上限 800 元/晚。餐费补贴每天 50 元。"]),
        make_doc("b.md", ["住宿报销上限 1500 元/晚。餐费补贴每天 60 元。"]),
    ]
    cands = conflicts(docs)
    assert len(cands) == 1
    assert cands[0].a_snippet == "住宿报销上限 800 元/晚"
    assert (cands[0].a_value, cands[0].b_value) == ("800", "1500")


def test_conflict_candidates_sorted_descending_similarity():
    docs = [
        make_doc("a.md", ["住宿报销上限 800 元/晚"]),
        make_doc("b.md", ["住宿报销上限 1500 元/晚"]),
        make_doc("c.md", ["住宿报销标准上限为 2000 元/晚"]),
    ]
    cands = conflicts(docs)
    assert [(c.a_chunk_id, c.b_chunk_id) for c in cands] == [
        ("a.md#0", "b.md#0"),
        ("a.md#0", "c.md#0"),
        ("b.md#0", "c.md#0"),
    ]
    assert [c.similarity for c in cands] == [1.0, 0.5, 0.5]


@pytest.mark.parametrize(
    ("unit", "a_val", "b_val"),
    [
        ("元", "800", "900"),
        ("万元", "1.5", "2.5"),
        ("%", "50", "80"),
        ("％", "50", "80"),
        ("天", "30", "15"),
        ("个工作日", "10", "12"),
        ("工作日", "10", "12"),
        ("个月", "6", "12"),
        ("年", "2024", "2025"),
        ("小时", "3.5", "2.5"),
        ("分钟", "30", "45"),
        ("次", "3", "4"),
        ("人", "20", "30"),
    ],
)
def test_value_units(unit, a_val, b_val):
    docs = [
        make_doc("a.md", [f"限额 {a_val} {unit}"]),
        make_doc("b.md", [f"限额 {b_val} {unit}"]),
    ]
    cands = conflicts(docs)
    assert len(cands) == 1
    assert (cands[0].a_value, cands[0].b_value) == (a_val, b_val)
    assert cands[0].involves_amount_or_date is True


def test_same_chunk_statements_never_paired():
    docs = [make_doc("a.md", ["住宿报销上限 800 元/晚。住宿报销上限 1500 元/晚。"])]
    assert conflicts(docs) == []


def test_same_document_different_chunks_are_paired():
    docs = [make_doc("a.md", ["住宿报销上限 800 元/晚。", "住宿报销上限 1500 元/晚。"])]
    cands = conflicts(docs)
    assert len(cands) == 1
    assert (cands[0].a_chunk_id, cands[0].b_chunk_id) == ("a.md#0", "a.md#1")


def test_chunk_order_follows_document_order():
    docs = [
        make_doc("z.md", ["住宿报销上限 1500 元/晚。"]),
        make_doc("a.md", ["住宿报销上限 800 元/晚。"]),
    ]
    cands = conflicts(docs)
    assert len(cands) == 1
    assert (cands[0].a_chunk_id, cands[0].b_chunk_id) == ("z.md#0", "a.md#0")
    assert (cands[0].a_value, cands[0].b_value) == ("1500", "800")


def test_paraphrase_boundaries():
    at_min_a, at_min_b = _pair_with_exact_jaccard(31, 22, 2000)
    assert jaccard(shingles(at_min_a), shingles(at_min_b)) == 0.55
    cands = paraphrases([make_doc("a.md", [at_min_a]), make_doc("b.md", [at_min_b])])
    assert len(cands) == 1
    assert cands[0].similarity == 0.55

    at_max_a, at_max_b = _pair_with_exact_jaccard(63, 56, 2400)
    assert jaccard(shingles(at_max_a), shingles(at_max_b)) == 0.8
    assert paraphrases([make_doc("a.md", [at_max_a]), make_doc("b.md", [at_max_b])]) == []

    below_a, below_b = _pair_with_exact_jaccard(13, 6, 3000)
    assert jaccard(shingles(below_a), shingles(below_b)) < 0.55
    assert paraphrases([make_doc("a.md", [below_a]), make_doc("b.md", [below_b])]) == []

    above_a, above_b = _pair_with_exact_jaccard(19, 18, 3400)
    assert jaccard(shingles(above_a), shingles(above_b)) > 0.8
    assert paraphrases([make_doc("a.md", [above_a]), make_doc("b.md", [above_b])]) == []


def test_paraphrase_respects_options():
    lo_a, lo_b = _pair_with_exact_jaccard(31, 22, 0)
    docs = [make_doc("a.md", [lo_a]), make_doc("b.md", [lo_b])]
    assert len(paraphrases(docs)) == 1
    assert paraphrases(docs, RuleOptions(paraphrase_min_similarity=0.6)) == []

    hi_a, hi_b = _pair_with_exact_jaccard(63, 56, 100)
    docs = [make_doc("a.md", [hi_a]), make_doc("b.md", [hi_b])]
    assert paraphrases(docs) == []
    raised = paraphrases(docs, RuleOptions(near_duplicate_threshold=0.85))
    assert len(raised) == 1
    assert raised[0].similarity == 0.8
    with pytest.raises(ValueError):
        RuleOptions(paraphrase_min_similarity=0.9, near_duplicate_threshold=0.85)


def test_paraphrase_zero_min_similarity_includes_disjoint_chunks():
    docs = [
        make_doc("a.md", ["住宿报销上限 800 元/晚。"]),
        make_doc("b.md", ["年假 30 天。"]),
    ]
    cands = paraphrases(docs, RuleOptions(paraphrase_min_similarity=0.0))
    assert len(cands) == 1
    assert cands[0].similarity == 0.0


def test_paraphrase_snippets_truncated_to_200_chars():
    text_a, text_b = _pair_with_exact_jaccard(249, 200, 0)
    assert len(text_a) > 200 and len(text_b) > 200
    cands = paraphrases([make_doc("a.md", [text_a]), make_doc("b.md", [text_b])])
    assert len(cands) == 1
    assert cands[0].a_snippet == text_a[:200]
    assert cands[0].b_snippet == text_b[:200]
    assert len(cands[0].a_snippet) == 200
    assert cands[0].similarity == round(jaccard(shingles(text_a), shingles(text_b)), 3)


def test_paraphrase_prefilter_matches_naive_scan():
    docs = [
        make_doc("p055.md", list(_pair_with_exact_jaccard(31, 22, 0))),
        make_doc("p065.md", list(_pair_with_exact_jaccard(33, 26, 300))),
        make_doc("p08.md", list(_pair_with_exact_jaccard(63, 56, 600))),
        make_doc("p09.md", list(_pair_with_exact_jaccard(19, 18, 900))),
        make_doc("p05.md", list(_pair_with_exact_jaccard(13, 6, 1200))),
        make_doc(
            "same.md",
            [
                "这是一段会被完全复制的制度文本，用于确认 1.0 不在范围内。",
                "这是一段会被完全复制的制度文本，用于确认 1.0 不在范围内。",
            ],
        ),
    ]
    rng = random.Random(20261222)
    alphabet = "合规审计财务预算合同验收"
    for d in range(3):
        texts = ["".join(rng.choice(alphabet) for _ in range(rng.randint(8, 20))) for _ in range(5)]
        docs.append(make_doc(f"r{d}.md", texts))

    options = RuleOptions()
    assert [(c.a_chunk_id, c.b_chunk_id, c.similarity) for c in paraphrases(docs, options)] == (
        _naive_paraphrase(docs, options)
    )
    pairs = {(a, b) for a, b, _ in _naive_paraphrase(docs, options)}
    assert ("p055.md#0", "p055.md#1") in pairs
    assert ("p065.md#0", "p065.md#1") in pairs
    assert ("p08.md#0", "p08.md#1") not in pairs
    assert ("p09.md#0", "p09.md#1") not in pairs
    assert ("p05.md#0", "p05.md#1") not in pairs
    assert ("same.md#0", "same.md#1") not in pairs


def test_paraphrase_sorted_descending_similarity():
    docs = [
        make_doc("a.md", list(_pair_with_exact_jaccard(33, 26, 0))),
        make_doc("b.md", list(_pair_with_exact_jaccard(19, 18, 300))),
    ]
    options = RuleOptions(near_duplicate_threshold=0.95)
    cands = paraphrases(docs, options)
    sims = [c.similarity for c in cands]
    assert sims == sorted(sims, reverse=True)
    assert sims[0] == 0.9
    assert ("a.md#0", "a.md#1") == (cands[-1].a_chunk_id, cands[-1].b_chunk_id)


def test_functions_do_not_mutate_inputs():
    docs = [
        make_doc("a.md", ["住宿报销上限 800 元/晚。"]),
        make_doc("b.md", ["住宿报销上限 1500 元/晚。"]),
    ]
    before = [doc.model_dump() for doc in docs]
    conflicts(docs)
    paraphrases(docs)
    assert [doc.model_dump() for doc in docs] == before


def test_empty_inputs_return_no_candidates():
    assert conflicts([]) == []
    assert paraphrases([]) == []
    assert conflicts([make_doc("a.md", [""])]) == []
    assert paraphrases([make_doc("a.md", [""]), make_doc("b.md", [""])]) == []


def _synthetic_texts(count: int) -> list[str]:
    rng = random.Random(20261222)
    clauses = [
        "须在三个工作日内提交书面申请并附上原始凭证",
        "应当经部门负责人审核后报归口管理部门备案",
        "由财务部门复核金额与预算科目后统一支付",
        "请通过内部办公系统在线发起流程并上传附件",
        "须提前向信息安全岗报备并完成风险评估",
        "应按照档案管理规定归档保存至少五年",
        "需在每季度末汇总执行情况并在例会上通报",
        "应在合同签署前完成法务审查与供应商准入",
        "由人力资源部门统一组织培训并记录学时",
        "须在设备到货后七个工作日内完成验收登记",
        "请对照年度预算指标提出调整申请并说明理由",
        "应当在公示期满无异议后报分管领导审批",
    ]
    return ["；".join(rng.sample(clauses, 3)) + "。" for _ in range(count)]


def test_performance_1000_chunks_under_two_seconds():
    texts = _synthetic_texts(1000)
    planted_a, planted_b = _pair_with_exact_jaccard(100, 80, 4000)
    texts[199] = planted_a
    texts[200] = planted_b
    docs = [make_doc(f"d{d}.md", texts[d * 100 : (d + 1) * 100]) for d in range(10)]

    start = time.perf_counter()
    cands = paraphrases(docs)
    elapsed = time.perf_counter() - start

    assert ("d1.md#99", "d2.md#0") in [(c.a_chunk_id, c.b_chunk_id) for c in cands]
    assert elapsed < 2.0, f"find_paraphrase_candidates took {elapsed:.2f}s"
