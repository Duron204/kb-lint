from kblint.textutil import jaccard, normalize_text, shingles


def test_normalize_collapses_whitespace_and_case():
    assert normalize_text(" Hello   World\n") == normalize_text("hello world")


def test_jaccard_identical_is_one_and_disjoint_is_zero():
    a = shingles("差旅住宿报销标准一线城市")
    assert jaccard(a, a) == 1.0 and jaccard(a, shingles("完全无关的内容")) == 0.0


def test_normalize_unifies_fullwidth_punctuation_and_strips_whitespace():
    assert normalize_text("ＡＢＣ，１２３！") == "abc,123!"
    assert normalize_text("  差旅\t制度　") == "差旅制度"
    assert normalize_text("") == ""


def test_shingles_ignore_spacing_case_and_punctuation_width():
    assert shingles("Hello World") == shingles("hello   world")
    assert shingles("住宿，标准") == shingles("住宿,标准")
    assert shingles("") == set()


def test_shingles_short_text_and_custom_n():
    assert shingles("a") == {"a"}
    assert shingles("abcd", n=3) == {"abc", "bcd"}


def test_jaccard_empty_sets_is_zero():
    assert jaccard(set(), set()) == 0.0
    assert jaccard(set(), shingles("有内容")) == 0.0
    assert jaccard(shingles("有内容"), set()) == 0.0


def test_jaccard_partial_overlap():
    a = shingles("差旅报销制度")
    b = shingles("差旅报销标准")
    expected = len(a & b) / len(a | b)
    assert 0.0 < jaccard(a, b) < 1.0
    assert jaccard(a, b) == expected
    assert jaccard(a, b) == jaccard(b, a)
