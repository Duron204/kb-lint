import random
import time
from datetime import date

from helpers import make_doc

from kblint.config import KblintConfig, RuleOptions
from kblint.models import Severity, Status
from kblint.rules import run_deterministic_rules
from kblint.textutil import jaccard, normalize_text, shingles

NOW = date(2026, 12, 22)


def run(docs, **cfg_kw):
    cfg = KblintConfig(**cfg_kw)
    return run_deterministic_rules(docs, RuleOptions(), cfg, NOW)


LONG_A = "住宿标准：一线城市 800 元/晚，二线城市 600 元/晚，凭发票报销。"
LONG_B = "报销流程：员工提交申请单，部门负责人审批，财务复核后打款。"
LONG_C = "年假规定：入职满一年可享受五天带薪年假，需提前三天申请。"


def test_exact_duplicate_chunks_grouped():
    t = "住宿标准：一线城市 800 元/晚，二线城市 600 元/晚，凭发票报销。"
    issues = run([make_doc("a.md", [t]), make_doc("b.md", [t])])
    dup = [i for i in issues if i.rule_id == "KB-DUP-001"]
    assert len(dup) == 1 and len(dup[0].chunk_ids) == 2 and dup[0].action == "delete"


def test_near_duplicate_pair_has_similarity_evidence():
    t = "住宿标准：一线城市 800 元/晚，二线城市 600 元/晚，凭发票报销。"
    issues = run([make_doc("a.md", [t]), make_doc("b.md", [t + "。"])])
    near = [i for i in issues if i.rule_id == "KB-DUP-002"]
    assert len(near) == 1 and near[0].evidence["similarity"] >= 0.8


def test_duplicate_document():
    body = "这是一段很长的制度正文，用来测试整篇文档的重复检测。" * 5
    issues = run([make_doc("a.md", [body]), make_doc("b.md", [body])])
    assert any(i.rule_id == "KB-DUP-003" for i in issues)


def test_disable_and_severity_override():
    t = "住宿标准：一线城市 800 元/晚，二线城市 600 元/晚，凭发票报销。"
    docs = [make_doc("a.md", [t]), make_doc("b.md", [t])]
    off = run(docs, disable=["KB-DUP-001"])
    assert not any(i.rule_id == "KB-DUP-001" for i in off)
    over = run(docs, severity={"KB-DUP-001": "minor"})
    assert all(i.severity.value == "minor" for i in over if i.rule_id == "KB-DUP-001")


def test_exact_duplicate_group_metadata_and_evidence():
    docs = [make_doc("a.md", [LONG_A]), make_doc("b.md", [LONG_A])]
    issues = run(docs)
    dup = [i for i in issues if i.rule_id == "KB-DUP-001"]
    assert len(dup) == 1
    issue = dup[0]
    assert issue.chunk_ids == ["a.md#0", "b.md#0"]
    assert issue.document_id == "a.md"
    assert issue.document_title == "a"
    assert issue.category == "duplicate"
    assert issue.severity is Severity.MAJOR
    assert issue.status is Status.CONFIRMED
    assert issue.evidence == {"count": 2}
    assert issue.suggestion


def test_short_exact_duplicates_are_not_flagged():
    docs = [make_doc("a.md", ["是。", "同意。"]), make_doc("b.md", ["是。", "同意。"])]
    issues = run(docs)
    assert not any(i.category == "duplicate" for i in issues)


def test_exact_duplicate_floor_respects_min_duplicate_chars_option():
    docs = [make_doc("a.md", ["重复短句"]), make_doc("b.md", ["重复短句"])]
    assert not any(i.rule_id == "KB-DUP-001" for i in run(docs))
    cfg = KblintConfig()
    issues = run_deterministic_rules(docs, RuleOptions(min_duplicate_chars=4), cfg, NOW)
    dup = [i for i in issues if i.rule_id == "KB-DUP-001"]
    assert len(dup) == 1


def test_near_duplicate_pair_within_same_document():
    docs = [make_doc("a.md", [LONG_A, LONG_A + "。"])]
    issues = run(docs)
    near = [i for i in issues if i.rule_id == "KB-DUP-002"]
    assert len(near) == 1
    issue = near[0]
    assert issue.chunk_ids == ["a.md#0", "a.md#1"]
    assert issue.document_id == "a.md"
    assert issue.document_title == "a"
    assert issue.category == "duplicate"
    assert issue.severity is Severity.MAJOR
    assert issue.action == "delete"
    assert 0.8 <= issue.evidence["similarity"] <= 1.0
    assert not any(i.rule_id == "KB-DUP-001" for i in issues)


def test_near_duplicate_threshold_option_is_respected():
    docs = [make_doc("a.md", [LONG_A]), make_doc("b.md", [LONG_A + "。"])]
    strict = run_deterministic_rules(docs, RuleOptions(near_duplicate_threshold=1.0), KblintConfig(), NOW)
    assert not any(i.rule_id == "KB-DUP-002" for i in strict)
    lenient = run_deterministic_rules(docs, RuleOptions(near_duplicate_threshold=0.8), KblintConfig(), NOW)
    assert any(i.rule_id == "KB-DUP-002" for i in lenient)


def test_duplicate_document_ignores_empty_and_short_documents():
    docs = [
        make_doc("e1.md", []),
        make_doc("e2.md", []),
        make_doc("s1.md", ["短文档"]),
        make_doc("s2.md", ["短文档"]),
    ]
    issues = run(docs)
    assert not any(i.category == "duplicate" for i in issues)


def test_duplicate_document_near_identical_evidence():
    body = "这是一段很长的制度正文，用来测试整篇文档的重复检测。" * 5
    docs = [make_doc("a.md", [body]), make_doc("b.md", [body + "。"])]
    issues = run(docs)
    dup3 = [i for i in issues if i.rule_id == "KB-DUP-003"]
    assert len(dup3) == 1
    issue = dup3[0]
    assert issue.document_id == "a.md"
    assert issue.document_title == "a"
    assert issue.chunk_ids == []
    assert issue.evidence["document_ids"] == ["a.md", "b.md"]
    assert issue.evidence["similarity"] >= 0.8
    assert issue.category == "duplicate"
    assert issue.severity is Severity.MAJOR
    assert issue.action == "delete"


def test_disable_and_severity_override_are_scoped_to_named_rule():
    docs = [
        make_doc("a.md", [LONG_A]),
        make_doc("b.md", [LONG_A]),
        make_doc("d.md", [LONG_C]),
        make_doc("e.md", [LONG_C + "。"]),
    ]
    baseline = {i.rule_id for i in run(docs)}
    assert {"KB-DUP-001", "KB-DUP-002", "KB-DUP-003"} <= baseline

    off = run(docs, disable=["KB-DUP-002"])
    assert not any(i.rule_id == "KB-DUP-002" for i in off)
    assert any(i.rule_id == "KB-DUP-001" for i in off)
    assert any(i.rule_id == "KB-DUP-003" for i in off)

    over = run(docs, severity={"KB-DUP-003": "minor"})
    dup3 = [i for i in over if i.rule_id == "KB-DUP-003"]
    assert dup3 and all(i.severity is Severity.MINOR for i in dup3)
    assert all(
        i.severity is Severity.MAJOR
        for i in over
        if i.category == "duplicate" and i.rule_id != "KB-DUP-003"
    )

    enum_over = run(docs, severity={"KB-DUP-001": Severity.CRITICAL})
    dup1 = [i for i in enum_over if i.rule_id == "KB-DUP-001"]
    assert dup1 and all(i.severity is Severity.CRITICAL for i in dup1)
    assert all(
        i.severity is Severity.MAJOR
        for i in enum_over
        if i.category == "duplicate" and i.rule_id != "KB-DUP-001"
    )


def test_severity_override_coerces_raw_string_values():
    docs = [make_doc("a.md", [LONG_A]), make_doc("b.md", [LONG_A])]
    cfg = KblintConfig.model_construct(severity={"KB-DUP-001": "minor"})
    issues = run_deterministic_rules(docs, RuleOptions(), cfg, NOW)
    dup1 = [i for i in issues if i.rule_id == "KB-DUP-001"]
    assert dup1 and all(i.severity is Severity.MINOR for i in dup1)
    assert all(
        i.severity is Severity.MAJOR
        for i in issues
        if i.category == "duplicate" and i.rule_id != "KB-DUP-001"
    )


def test_issue_ids_are_sequential_per_rule_and_unique():
    docs = [
        make_doc("a.md", [LONG_A]),
        make_doc("b.md", [LONG_A]),
        make_doc("c.md", [LONG_B]),
        make_doc("d.md", [LONG_B]),
        make_doc("e.md", [LONG_C, LONG_C + "。", LONG_C + "。。"]),
    ]
    issues = run(docs)
    ids = [i.id for i in issues]
    assert len(ids) == len(set(ids))
    dup1 = [i.id for i in issues if i.rule_id == "KB-DUP-001"]
    assert dup1 == ["KB-DUP-001-001", "KB-DUP-001-002"]
    near = [i for i in issues if i.rule_id == "KB-DUP-002"]
    assert len(near) == 3
    assert [i.id for i in near] == ["KB-DUP-002-001", "KB-DUP-002-002", "KB-DUP-002-003"]
    dup3 = [i for i in issues if i.rule_id == "KB-DUP-003"]
    assert [i.id for i in dup3] == [f"KB-DUP-003-{n:03d}" for n in range(1, len(dup3) + 1)]


def _synthetic_chunks(count: int) -> list[str]:
    rng = random.Random(20261222)
    actions = [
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
    conditions = [
        "涉及金额超过五千元人民币的项目",
        "跨部门协作且需要共享数据的场景",
        "涉及外部供应商或合作单位的业务",
        "在节假日期间发生的紧急事项",
        "与年度重点工作任务相关的支出",
        "涉及重要设备采购与维护的事项",
        "新入职员工在试用期内的相关申请",
        "涉及客户个人信息处理的全部流程",
        "需要变更既定流程或审批权限的情形",
        "涉及固定资产盘点与处置的工作",
        "在境外或异地开展的业务活动",
        "涉及信息系统上线或重大变更的操作",
    ]
    departments = [
        "由综合管理办公室负责解释",
        "由财务部负责监督执行",
        "由人力资源部负责组织落实",
        "由信息技术部负责技术支持",
        "由法务合规部负责审核把关",
        "由采购中心负责具体实施",
        "由审计部负责定期抽查",
        "由各业务部门负责日常管理",
        "由质量管理部负责过程监控",
        "由行政后勤部负责保障",
        "由战略发展部负责统筹协调",
        "由风险管理部负责评估报告",
    ]
    return [
        f"条款编码{i:04d}-{(i * 7919) % 100000:05d}-{(i * 104729) % 100000:05d}：{rng.choice(actions)}，"
        f"{rng.choice(conditions)}，{rng.choice(departments)}。"
        for i in range(count)
    ]


def _naive_near_pairs(chunks, threshold):
    found = []
    for i in range(len(chunks)):
        a = chunks[i]
        sa = shingles(a.text)
        for j in range(i + 1, len(chunks)):
            b = chunks[j]
            if normalize_text(a.text) == normalize_text(b.text):
                continue
            score = jaccard(sa, shingles(b.text))
            if score >= threshold:
                found.append(((a.id, b.id), round(score, 3)))
    return found


def _pair_with_exact_jaccard(size, shared, offset):
    """构造两个 shingle 集合大小均为 size、交集大小 shared 的不同文本（Jaccard = shared/(2*size-shared)）。"""
    chars = [chr(0x3400 + offset + i) for i in range(size + 1)]
    extra = [chr(0x3400 + offset + 500 + i) for i in range(size - shared)]
    return "".join(chars), "".join(chars[: shared + 1] + extra)


def _collect_near_issues(docs, threshold):
    options = RuleOptions(
        near_duplicate_threshold=threshold,
        paraphrase_min_similarity=min(0.1, threshold / 2),
    )
    issues = run_deterministic_rules(docs, options, KblintConfig(), NOW)
    return [
        ((i.chunk_ids[0], i.chunk_ids[1]), i.evidence["similarity"])
        for i in issues
        if i.rule_id == "KB-DUP-002"
    ]


def test_near_duplicate_exact_08_boundary_at_default_threshold():
    text_a, text_b = _pair_with_exact_jaccard(63, 56, 0)
    assert len(shingles(text_a)) == 63 and len(shingles(text_b)) == 63
    assert len(shingles(text_a) & shingles(text_b)) == 56
    assert jaccard(shingles(text_a), shingles(text_b)) == 0.8

    docs = [make_doc("a.md", [text_a]), make_doc("b.md", [text_b])]
    near = [i for i in run(docs) if i.rule_id == "KB-DUP-002"]
    assert len(near) == 1
    assert near[0].chunk_ids == ["a.md#0", "b.md#0"]
    assert near[0].evidence["similarity"] == 0.8


def test_near_duplicate_exact_boundary_pairs_are_found():
    cases = [
        (0.3, 13, 6),
        (0.55, 31, 22),
        (0.8, 63, 56),
        (0.9, 19, 18),
    ]
    for offset, (threshold, size, shared) in enumerate(cases):
        text_a, text_b = _pair_with_exact_jaccard(size, shared, offset * 300)
        assert len(shingles(text_a)) == size
        assert len(shingles(text_b)) == size
        assert len(shingles(text_a) & shingles(text_b)) == shared
        assert jaccard(shingles(text_a), shingles(text_b)) == threshold

        docs = [make_doc("a.md", [text_a]), make_doc("b.md", [text_b])]
        assert _collect_near_issues(docs, threshold) == [
            (("a.md#0", "b.md#0"), round(threshold, 3))
        ]
        assert _collect_near_issues(docs, threshold + 0.01) == []


def _near_duplicate_corpus():
    docs = [
        make_doc("p08.md", list(_pair_with_exact_jaccard(63, 56, 0))),
        make_doc("p055.md", list(_pair_with_exact_jaccard(31, 22, 300))),
        make_doc("p03.md", list(_pair_with_exact_jaccard(13, 6, 600))),
        make_doc("p09.md", list(_pair_with_exact_jaccard(19, 18, 900))),
        make_doc("p10.md", ["abababababab", "babababababa"]),
        make_doc("p02.md", ["hello world", "h有llo一ords"]),
        make_doc(
            "exact.md",
            ["住宿标准：一线城市 800 元/晚。", " 住宿标准：一线城市 800元/晚。 "],
        ),
    ]
    rng = random.Random(11)
    alphabet = "合规审计财务预算合同验收"
    for d in range(3):
        texts = [
            "".join(rng.choice(alphabet) for _ in range(rng.randint(8, 20))) for _ in range(4)
        ]
        docs.append(make_doc(f"r{d}.md", texts))
    return docs


def test_near_duplicate_prefilter_matches_naive_scan_non_vacuously():
    docs = _near_duplicate_corpus()
    chunks = [c for d in docs for c in d.chunks]
    planted = [
        (("p10.md#0", "p10.md#1"), 1.0),
        (("p09.md#0", "p09.md#1"), 0.9),
        (("p08.md#0", "p08.md#1"), 0.8),
        (("p055.md#0", "p055.md#1"), 0.55),
        (("p03.md#0", "p03.md#1"), 0.3),
        (("p02.md#0", "p02.md#1"), 0.2),
    ]
    for threshold in (0.2, 0.3, 0.55, 0.8, 1.0):
        expected = _naive_near_pairs(chunks, threshold)
        expected_pairs = {pair for pair, _ in expected}
        assert expected, f"naive expectation is empty at threshold {threshold}"
        for pair, planted_jaccard in planted:
            if planted_jaccard >= threshold:
                assert pair in expected_pairs, (threshold, pair)
            else:
                assert pair not in expected_pairs, (threshold, pair)
        assert _collect_near_issues(docs, threshold) == expected


def test_near_duplicate_issue_cap_limits_report_explosion():
    from kblint.rules.duplicate import NEAR_DUPLICATE_MAX_ISSUES

    base = "合规审计财务预算合同验收" * 20
    texts = [f"{base}{chr(0x3400 + index)}" for index in range(24)]
    docs = [make_doc(f"d{index}.md", [text]) for index, text in enumerate(texts)]
    issues = run(docs)
    near = [i for i in issues if i.rule_id == "KB-DUP-002"]
    assert len(near) == NEAR_DUPLICATE_MAX_ISSUES
    assert NEAR_DUPLICATE_MAX_ISSUES == 200


def test_performance_2000_chunks_under_two_seconds():
    texts = _synthetic_chunks(2000)
    near_a = "特种设备年检要求：压力容器每年检验一次，电梯每十五日进行一次维护保养并留存记录。"
    near_b = "特种设备年检要求：压力容器每年检验一次，电梯每十五日进行一次维护保养并保存记录。"
    texts[199] = near_a
    texts[200] = near_b
    docs = [make_doc(f"d{d}.md", texts[d * 200 : (d + 1) * 200]) for d in range(10)]

    start = time.perf_counter()
    issues = run_deterministic_rules(docs, RuleOptions(), KblintConfig(), NOW)
    elapsed = time.perf_counter() - start

    near = [i for i in issues if i.rule_id == "KB-DUP-002"]
    assert ["d0.md#199", "d1.md#0"] in [i.chunk_ids for i in near]
    assert elapsed < 2.0, f"run_deterministic_rules took {elapsed:.2f}s"
