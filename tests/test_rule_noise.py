from datetime import date

from helpers import make_doc

from kblint.config import KblintConfig, RuleOptions
from kblint.models import Severity
from kblint.rules import ALL_RULES, run_deterministic_rules
from kblint.rules.noise import NOISE_RULES

NOW = date(2026, 12, 22)

CLEAN_TEXT = (
    "员工因公出差产生的城市间交通费、住宿费和伙食补助费，"
    "按照公司差旅费管理办法规定的标准据实报销，超标准部分由个人自行承担。"
)

BOILERPLATE = "本文件仅供内部使用，请勿外传。"


def run(docs, options=None, **cfg_kw):
    cfg = KblintConfig(**cfg_kw)
    return run_deterministic_rules(docs, options or RuleOptions(), cfg, NOW)


def noise_issues(docs, rule_id=None, options=None, **cfg_kw):
    issues = [i for i in run(docs, options, **cfg_kw) if i.category == "noise"]
    if rule_id is not None:
        issues = [i for i in issues if i.rule_id == rule_id]
    return issues


def test_garbage_chars_major_and_minor():
    major_text = "�" * 5 + "正常内容" * 10
    assert len(major_text) == 45
    issues = noise_issues([make_doc("bad.md", [major_text])], "KB-NOI-001")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.category == "noise"
    assert issue.severity is Severity.MAJOR
    assert issue.action == "re-ingest"
    assert issue.chunk_ids == ["bad.md#0"]
    assert issue.document_id == "bad.md"
    assert issue.document_title == "bad"
    assert issue.evidence == {"ratio": 0.1111, "count": 5}
    assert "乱码" in issue.message
    assert "重新入库" in issue.suggestion
    assert "PDF" in issue.suggestion

    minor_text = "�" + "正常内容" * 10
    minor = noise_issues([make_doc("minor.md", [minor_text])], "KB-NOI-001")
    assert len(minor) == 1
    assert minor[0].severity is Severity.MINOR
    assert minor[0].evidence == {"ratio": round(1 / 41, 4), "count": 1}


def test_garbage_char_classes_and_exclusions():
    control = noise_issues([make_doc("c0.md", ["\x00\x01" + "正常内容" * 5])], "KB-NOI-001")
    assert len(control) == 1
    assert control[0].severity is Severity.MINOR
    assert control[0].evidence["count"] == 2

    c1 = noise_issues([make_doc("c1.md", ["\x85" + "正常内容" * 5])], "KB-NOI-001")
    assert len(c1) == 1
    assert c1[0].evidence["count"] == 1

    pua = noise_issues([make_doc("pua.md", ["" + "正常内容" * 5])], "KB-NOI-001")
    assert len(pua) == 1
    assert pua[0].evidence["count"] == 1

    supp = noise_issues([make_doc("supp.md", ["\U000f0000" + "a" * 30])], "KB-NOI-001")
    assert len(supp) == 1
    assert supp[0].evidence == {"ratio": round(1 / 31, 4), "count": 1}

    whitespace = noise_issues(
        [make_doc("ws.md", ["正常内容\n\t\r" * 5])], "KB-NOI-001"
    )
    assert whitespace == []

    below = noise_issues([make_doc("ok.md", ["�" + "a" * 99])], "KB-NOI-001")
    assert below == []

    empty = noise_issues([make_doc("empty.md", [""])], "KB-NOI-001")
    assert empty == []


def test_mojibake_cp1252_and_latin1_forms():
    mojibake = "æ˜¯ä¸ªäºº" * 5
    assert len(mojibake) == 45
    issues = noise_issues([make_doc("moji.md", [mojibake])], "KB-NOI-002")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.category == "noise"
    assert issue.severity is Severity.MAJOR
    assert issue.action == "re-ingest"
    assert issue.chunk_ids == ["moji.md#0"]
    assert issue.evidence == {"ratio": round(30 / 45, 4), "matches": 15}
    assert "乱码" in issue.message or "误解码" in issue.message
    assert issue.suggestion
    assert "UTF-8" in issue.suggestion

    latin1 = "Ã©" * 5
    latin1_issues = noise_issues([make_doc("l1.md", [latin1])], "KB-NOI-002")
    assert len(latin1_issues) == 1
    assert latin1_issues[0].severity is Severity.MAJOR
    assert latin1_issues[0].evidence == {"ratio": 1.0, "matches": 5}

    cp1252 = "â€™" * 3
    cp1252_issues = noise_issues([make_doc("cp.md", [cp1252])], "KB-NOI-002")
    assert len(cp1252_issues) == 1
    assert cp1252_issues[0].evidence == {"ratio": round(6 / 9, 4), "matches": 3}


def test_mojibake_threshold_boundary():
    at_threshold = noise_issues([make_doc("a.md", ["Ã©" + "a" * 398])], "KB-NOI-002")
    assert len(at_threshold) == 1
    assert at_threshold[0].severity is Severity.MAJOR
    assert at_threshold[0].evidence == {"ratio": 0.005, "matches": 1}

    below = noise_issues([make_doc("b.md", ["Ã©" + "a" * 399])], "KB-NOI-002")
    assert below == []


def test_mojibake_ignores_clean_and_accented_text():
    assert noise_issues([make_doc("clean.md", [CLEAN_TEXT])], "KB-NOI-002") == []

    english = "The quick brown fox jumps over the lazy dog, again and again."
    assert noise_issues([make_doc("en.md", [english])], "KB-NOI-002") == []

    accented = "café résumé naïve"
    assert noise_issues([make_doc("fr.md", [accented])], "KB-NOI-002") == []


def test_repeated_boilerplate_lines():
    docs = [
        make_doc("a.md", [BOILERPLATE, "甲文档单独的第一段正文。"]),
        make_doc("b.md", [BOILERPLATE, "乙文档单独的第二段正文。"]),
        make_doc("c.md", [BOILERPLATE, "丙文档单独的第三段正文。"]),
    ]
    issues = noise_issues(docs, "KB-NOI-003")
    assert len(issues) == 3
    for issue, doc_id in zip(issues, ["a.md", "b.md", "c.md"]):
        assert issue.category == "noise"
        assert issue.severity is Severity.MINOR
        assert issue.action == "re-ingest"
        assert issue.document_id == doc_id
        assert issue.document_title == doc_id[:-3]
        assert issue.chunk_ids == []
        assert issue.evidence == {"line": BOILERPLATE, "doc_count": 3}
        assert "3 篇文档" in issue.message
        assert "样板行" in issue.message
        assert "重新入库" in issue.suggestion


def test_boilerplate_threshold_and_short_lines():
    two_docs = [make_doc("a.md", [BOILERPLATE]), make_doc("b.md", [BOILERPLATE])]
    assert noise_issues(two_docs, "KB-NOI-003") == []

    two_of_three = [
        make_doc("a.md", [BOILERPLATE]),
        make_doc("b.md", [BOILERPLATE]),
        make_doc("c.md", ["丙文档单独的正文内容。"]),
    ]
    assert noise_issues(two_of_three, "KB-NOI-003") == []

    short_lines = [
        make_doc("a.md", ["第 1 页", "一二三四五六七八九"]),
        make_doc("b.md", ["第 1 页", "一二三四五六七八九"]),
        make_doc("c.md", ["第 1 页", "一二三四五六七八九"]),
    ]
    assert noise_issues(short_lines, "KB-NOI-003") == []

    exact_ten = "一二三四五六七八九十"
    ten_char_docs = [
        make_doc("a.md", [exact_ten]),
        make_doc("b.md", [exact_ten]),
        make_doc("c.md", [exact_ten]),
    ]
    ten_issues = noise_issues(ten_char_docs, "KB-NOI-003")
    assert len(ten_issues) == 3
    assert [i.evidence["line"] for i in ten_issues] == [exact_ten] * 3


def test_boilerplate_normalizes_variants_and_preserves_order():
    docs = [
        make_doc("a.md", ["INTERNAL USE ONLY", "SECOND SHARED FOOTER LINE"]),
        make_doc("b.md", ["internal use only", "second shared footer line"]),
        make_doc(
            "c.md",
            ["  Internal  Use Only  ", "Second  Shared Footer Line"],
        ),
    ]
    issues = noise_issues(docs, "KB-NOI-003")
    assert [(i.document_id, i.evidence["line"]) for i in issues] == [
        ("a.md", "INTERNAL USE ONLY"),
        ("a.md", "SECOND SHARED FOOTER LINE"),
        ("b.md", "internal use only"),
        ("b.md", "second shared footer line"),
        ("c.md", "Internal  Use Only"),
        ("c.md", "Second  Shared Footer Line"),
    ]
    assert all(i.evidence["doc_count"] == 3 for i in issues)


def test_boilerplate_counts_distinct_documents_and_truncates_line():
    dup_in_doc = [
        make_doc("a.md", [BOILERPLATE, BOILERPLATE, "甲文单独正文内容。"]),
        make_doc("b.md", [BOILERPLATE, "乙文单独正文内容。"]),
        make_doc("c.md", [BOILERPLATE, "丙文单独正文内容。"]),
    ]
    issues = noise_issues(dup_in_doc, "KB-NOI-003")
    assert len(issues) == 3
    assert [i.document_id for i in issues] == ["a.md", "b.md", "c.md"]
    assert all(i.evidence["doc_count"] == 3 for i in issues)

    long_line = "页眉样板文字" * 10
    assert len(long_line) > 40
    long_docs = [
        make_doc("a.md", [long_line]),
        make_doc("b.md", [long_line]),
        make_doc("c.md", [long_line]),
    ]
    long_issues = noise_issues(long_docs, "KB-NOI-003")
    assert len(long_issues) == 3
    assert all(i.evidence["line"] == long_line[:40] for i in long_issues)
    assert all(len(i.evidence["line"]) == 40 for i in long_issues)


def test_boilerplate_respects_options():
    docs = [
        make_doc("a.md", [BOILERPLATE]),
        make_doc("b.md", [BOILERPLATE]),
        make_doc("c.md", [BOILERPLATE]),
        make_doc("d.md", [BOILERPLATE]),
        make_doc("e.md", [BOILERPLATE]),
    ]
    assert len(noise_issues(docs, "KB-NOI-003")) == 5

    strict = RuleOptions(boilerplate_min_docs=6)
    assert noise_issues(docs, "KB-NOI-003", options=strict) == []

    four_docs = [
        make_doc("a.md", [BOILERPLATE]),
        make_doc("b.md", [BOILERPLATE]),
        make_doc("c.md", ["丙文档单独的正文内容。"]),
        make_doc("d.md", ["丁文档单独的正文内容。"]),
    ]
    assert noise_issues(four_docs, "KB-NOI-003") == []
    relaxed = RuleOptions(boilerplate_min_docs=2, boilerplate_doc_ratio=0.5)
    relaxed_issues = noise_issues(four_docs, "KB-NOI-003", options=relaxed)
    assert [i.document_id for i in relaxed_issues] == ["a.md", "b.md"]

    eight_docs = [
        *[make_doc(f"hit{i}.md", [BOILERPLATE]) for i in range(3)],
        *[make_doc(f"miss{i}.md", [f"第{i}篇独立正文内容。"]) for i in range(5)],
    ]
    ratio_options = RuleOptions(boilerplate_min_docs=1, boilerplate_doc_ratio=0.4)
    assert noise_issues(eight_docs, "KB-NOI-003", options=ratio_options) == []
    eight_docs[3] = make_doc("hit3.md", [BOILERPLATE])
    ratio_issues = noise_issues(eight_docs, "KB-NOI-003", options=ratio_options)
    assert len(ratio_issues) == 4


def test_mixed_width_punctuation():
    text = "规定（试行）,标准,流程;时限：3天."
    assert len(text) == 19
    issues = noise_issues([make_doc("mix.md", [text])], "KB-NOI-004")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.category == "noise"
    assert issue.severity is Severity.MINOR
    assert issue.action == "re-ingest"
    assert issue.chunk_ids == ["mix.md#0"]
    assert issue.evidence == {
        "fullwidth": 1,
        "halfwidth": 4,
        "fullwidth_ratio": round(1 / 19, 4),
        "halfwidth_ratio": round(4 / 19, 4),
    }
    assert "全角" in issue.message and "半角" in issue.message
    assert "重新入库" in issue.suggestion

    full = "规定（试行），标准，流程；时限：3天。"
    assert noise_issues([make_doc("full.md", [full])], "KB-NOI-004") == []
    half = "规定(试行),标准,流程;时限:3天."
    assert noise_issues([make_doc("half.md", [half])], "KB-NOI-004") == []


def test_mixed_width_punctuation_threshold_boundaries():
    below = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉，戌."
    assert len(below) == 23
    assert noise_issues([make_doc("below.md", [below])], "KB-NOI-004") == []

    one_sided_full = "，" * 5 + "." + "a" * 94
    assert noise_issues(
        [make_doc("one.md", [one_sided_full])], "KB-NOI-004"
    ) == []
    one_sided_half = "." * 5 + "，" + "a" * 94
    assert noise_issues(
        [make_doc("two.md", [one_sided_half])], "KB-NOI-004"
    ) == []

    both_at_threshold = "，" * 5 + "." * 5 + "a" * 90
    assert len(noise_issues([make_doc("edge.md", [both_at_threshold])], "KB-NOI-004")) == 1

    empty = noise_issues([make_doc("empty.md", [""])], "KB-NOI-004")
    assert empty == []


def test_clean_text_has_no_noise_issues():
    assert noise_issues([make_doc("clean.md", [CLEAN_TEXT])]) == []


def test_noise_disable_and_severity_override():
    doc = make_doc("bad.md", ["�" * 5 + "正常内容" * 10])
    off = run([doc], disable=["KB-NOI-001"])
    assert not any(i.rule_id == "KB-NOI-001" for i in off)

    over = run([doc], severity={"KB-NOI-001": "critical"})
    noi1 = [i for i in over if i.rule_id == "KB-NOI-001"]
    assert noi1 and all(i.severity is Severity.CRITICAL for i in noi1)


def test_noise_chunk_issue_autofills_document_fields():
    doc = make_doc("policy/travel.md", ["�" * 5 + "正常内容" * 10], title="差旅制度")
    issues = noise_issues([doc], "KB-NOI-001")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.document_id == "policy/travel.md"
    assert issue.document_title == "差旅制度"
    assert issue.chunk_ids == ["policy/travel.md#0"]
    assert issue.id == "KB-NOI-001-001"


def test_noise_rules_do_not_mutate_inputs():
    docs = [
        make_doc("a.md", ["�" * 5 + "正常内容" * 10, BOILERPLATE]),
        make_doc("b.md", ["规定（试行）,标准,流程;时限：3天.", BOILERPLATE]),
        make_doc("c.md", ["æ˜¯ä¸ªäºº" * 5, BOILERPLATE]),
    ]
    before = [doc.model_dump() for doc in docs]
    run(docs)
    assert [doc.model_dump() for doc in docs] == before


def test_noise_rules_registered_in_order():
    assert [spec.rule_id for spec in NOISE_RULES] == [
        "KB-NOI-001",
        "KB-NOI-002",
        "KB-NOI-003",
        "KB-NOI-004",
    ]
    assert all(spec.category == "noise" for spec in NOISE_RULES)
    assert [spec.default_severity for spec in NOISE_RULES] == [
        Severity.MINOR,
        Severity.MAJOR,
        Severity.MINOR,
        Severity.MINOR,
    ]
    assert [spec.rule_id for spec in ALL_RULES if spec.category == "noise"] == [
        "KB-NOI-001",
        "KB-NOI-002",
        "KB-NOI-003",
        "KB-NOI-004",
    ]
