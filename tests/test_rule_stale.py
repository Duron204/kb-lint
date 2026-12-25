from datetime import date, datetime

from helpers import make_doc

from kblint.config import KblintConfig, RuleOptions
from kblint.models import Severity
from kblint.rules import run_deterministic_rules
from kblint.rules.stale import parse_iso_date

NOW = date(2026, 12, 22)


def run(docs, **cfg_kw):
    cfg = KblintConfig(**cfg_kw)
    return run_deterministic_rules(docs, RuleOptions(), cfg, NOW)


def issues_for(docs, rule_id):
    return [i for i in run(docs) if i.rule_id == rule_id]


def test_old_date_flags_sta_001():
    old = issues_for([make_doc("a.md", ["旧制度正文……"], date="2024-01-01")], "KB-STA-001")
    assert len(old) == 1
    issue = old[0]
    assert issue.category == "stale"
    assert issue.severity is Severity.MAJOR
    assert issue.action == "re-ingest"
    assert issue.document_id == "a.md"
    assert issue.document_title == "a"
    assert issue.chunk_ids == []
    assert issue.evidence == {"date": "2024-01-01", "age_days": (NOW - date(2024, 1, 1)).days}
    assert issue.message and issue.suggestion

    fresh = issues_for([make_doc("a.md", ["新制度正文……"], date="2026-11-01")], "KB-STA-001")
    assert fresh == []


def test_version_family_flags_older():
    docs = [
        make_doc("差旅制度-2024.md", ["旧版差旅制度正文"], date="2024-01-01"),
        make_doc("差旅制度-2025.md", ["新版差旅制度正文"], date="2025-01-01"),
    ]
    issues = issues_for(docs, "KB-STA-002")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.document_id == "差旅制度-2024.md"
    assert issue.document_title == "差旅制度-2024"
    assert issue.category == "stale"
    assert issue.severity is Severity.MAJOR
    assert issue.action == "delete"
    assert issue.chunk_ids == []
    assert issue.evidence == {"family": "差旅制度", "newest": "差旅制度-2025.md"}
    assert issue.message and issue.suggestion


def test_expires_superseded_draft_review_effective():
    expires = issues_for([make_doc("exp.md", ["已过期文档正文"], expires="2026-01-01")], "KB-STA-003")
    assert len(expires) == 1
    assert expires[0].category == "stale"
    assert expires[0].severity is Severity.MAJOR
    assert expires[0].action == "delete"
    assert expires[0].evidence == {"expires": "2026-01-01"}
    assert expires[0].document_id == "exp.md"

    superseded = issues_for(
        [make_doc("old.md", ["已被取代的文档正文"], superseded_by="x")], "KB-STA-004"
    )
    assert len(superseded) == 1
    assert superseded[0].category == "stale"
    assert superseded[0].severity is Severity.MAJOR
    assert superseded[0].action == "delete"
    assert superseded[0].evidence == {"superseded_by": "x"}
    assert superseded[0].document_id == "old.md"

    draft = issues_for([make_doc("draft.md", ["草稿文档正文"], status="draft")], "KB-STA-005")
    assert len(draft) == 1
    assert draft[0].category == "stale"
    assert draft[0].severity is Severity.MAJOR
    assert draft[0].action == "delete"
    assert draft[0].evidence == {"status": "draft"}
    assert draft[0].document_id == "draft.md"

    review = issues_for(
        [make_doc("review.md", ["待复核文档正文"], review_by="2026-01-01")], "KB-STA-006"
    )
    assert len(review) == 1
    assert review[0].category == "stale"
    assert review[0].severity is Severity.MINOR
    assert review[0].action == "review"
    assert review[0].evidence == {"review_by": "2026-01-01"}
    assert review[0].document_id == "review.md"

    effective = issues_for(
        [make_doc("future.md", ["尚未生效文档正文"], effective="2027-01-01")], "KB-STA-007"
    )
    assert len(effective) == 1
    assert effective[0].category == "stale"
    assert effective[0].severity is Severity.MAJOR
    assert effective[0].action == "delete"
    assert effective[0].evidence == {"effective": "2027-01-01"}
    assert effective[0].document_id == "future.md"


def test_bad_date_string_ignored():
    issues = run([make_doc("a.md", ["正文内容"], date="去年")])
    assert not [i for i in issues if i.rule_id.startswith("KB-STA-")]


def test_parse_iso_date_formats_and_junk():
    assert parse_iso_date("2024-01-01") == date(2024, 1, 1)
    assert parse_iso_date("2024/03/05") == date(2024, 3, 5)
    assert parse_iso_date("2024年3月1日") == date(2024, 3, 1)
    assert parse_iso_date("2024-01-01 00:00:00") == date(2024, 1, 1)
    assert parse_iso_date("2024年3月1日 08:00") == date(2024, 3, 1)
    assert parse_iso_date(" 2024-01-01 ") == date(2024, 1, 1)
    assert parse_iso_date(date(2024, 1, 1)) == date(2024, 1, 1)
    assert parse_iso_date(datetime(2024, 1, 1, 12, 30)) == date(2024, 1, 1)
    for junk in ("去年", "", "   ", None, "2024-13-40", "2024-02-30", 20240101, 123, "not a date"):
        assert parse_iso_date(junk) is None


def test_frontmatter_slash_date_is_parsed():
    issues = issues_for([make_doc("a.md", ["正文"], date="2025/06/01")], "KB-STA-001")
    assert len(issues) == 1
    assert issues[0].evidence == {
        "date": "2025-06-01",
        "age_days": (NOW - date(2025, 6, 1)).days,
    }


def test_stale_max_age_option_is_respected():
    doc = make_doc("a.md", ["正文"], date="2026-11-01")
    assert issues_for([doc], "KB-STA-001") == []
    strict = run_deterministic_rules(
        [doc], RuleOptions(stale_max_age_days=30), KblintConfig(), NOW
    )
    assert len([i for i in strict if i.rule_id == "KB-STA-001"]) == 1


def test_valid_until_acts_as_expires():
    issues = issues_for([make_doc("v.md", ["正文"], valid_until="2025/12/31")], "KB-STA-003")
    assert len(issues) == 1
    assert issues[0].evidence == {"expires": "2025-12-31"}
    assert issues[0].action == "delete"


def test_lifecycle_date_boundaries_are_not_flagged():
    today = NOW.isoformat()
    assert issues_for([make_doc("e.md", ["正文"], expires=today)], "KB-STA-003") == []
    assert issues_for([make_doc("r.md", ["正文"], review_by=today)], "KB-STA-006") == []
    assert issues_for([make_doc("f.md", ["正文"], effective=today)], "KB-STA-007") == []


def test_supersedes_flags_target_when_present():
    docs = [
        make_doc("old.md", ["旧版正文内容"]),
        make_doc("new.md", ["新版正文内容"], supersedes="old.md"),
    ]
    issues = issues_for(docs, "KB-STA-004")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.document_id == "old.md"
    assert issue.document_title == "old"
    assert issue.category == "stale"
    assert issue.severity is Severity.MAJOR
    assert issue.action == "delete"
    assert issue.evidence["superseded_by"] == "new.md"


def test_supersedes_target_absent_no_issue():
    docs = [make_doc("new.md", ["新版正文内容"], supersedes="gone.md")]
    assert issues_for(docs, "KB-STA-004") == []


def test_superseded_by_and_supersedes_same_pair_single_issue():
    docs = [
        make_doc("old.md", ["旧版正文内容"], superseded_by="new.md"),
        make_doc("new.md", ["新版正文内容"], supersedes="old.md"),
    ]
    issues = issues_for(docs, "KB-STA-004")
    assert len(issues) == 1
    assert issues[0].document_id == "old.md"
    assert issues[0].evidence["superseded_by"] == "new.md"


def test_withdrawn_and_archived_status_flagged():
    for status in ("withdrawn", "archived", "Draft", " Archived "):
        issues = issues_for([make_doc("a.md", ["正文"], status=status)], "KB-STA-005")
        assert len(issues) == 1
        normalized = status.strip().lower()
        assert issues[0].evidence == {"status": normalized}
        assert issues[0].action == "delete"
        assert issues[0].severity is Severity.MAJOR
    for status in ("active", "published", "", None):
        assert issues_for([make_doc("a.md", ["正文"], status=status)], "KB-STA-005") == []


def test_newest_tie_break_by_version():
    docs = [
        make_doc("制度-v3.9.md", ["旧版正文"], title="人事制度", version="3.9", date="2025-01-01"),
        make_doc(
            "制度-v3.10.md", ["新版正文"], title="人事制度", version="3.10", date="2025-01-01"
        ),
    ]
    issues = issues_for(docs, "KB-STA-002")
    assert len(issues) == 1
    assert issues[0].document_id == "制度-v3.9.md"
    assert issues[0].evidence == {"family": "人事制度", "newest": "制度-v3.10.md"}


def test_newest_tie_break_by_doc_id():
    docs = [
        make_doc("制度-2024.md", ["正文乙"], title="人事制度", date="2025-01-01"),
        make_doc("制度-2025.md", ["正文甲"], title="人事制度", date="2025-01-01"),
    ]
    issues = issues_for(docs, "KB-STA-002")
    assert len(issues) == 1
    assert issues[0].document_id == "制度-2024.md"
    assert issues[0].evidence["newest"] == "制度-2025.md"


def test_family_strips_markers_and_ignores_empty_family():
    docs = [
        make_doc("a.md", ["正文甲"], title="2024版"),
        make_doc("b.md", ["正文乙"], title="2025版"),
    ]
    assert issues_for(docs, "KB-STA-002") == []

    mixed = [
        make_doc("x.md", ["正文丙"], title="差旅制度 v2", date="2024-01-01"),
        make_doc("y.md", ["正文丁"], title="差旅制度（2025）", date="2025-01-01"),
    ]
    issues = issues_for(mixed, "KB-STA-002")
    assert len(issues) == 1
    assert issues[0].document_id == "x.md"
    assert issues[0].evidence == {"family": "差旅制度", "newest": "y.md"}


def test_single_doc_family_and_unmarked_docs_not_flagged():
    docs = [
        make_doc("差旅制度-2024.md", ["正文甲"], date="2025-01-01"),
        make_doc("报销制度-2024.md", ["正文乙"], date="2025-01-01"),
        make_doc("年假规定.md", ["正文丙"], date="2025-01-01"),
    ]
    assert issues_for(docs, "KB-STA-002") == []


def test_new_version_without_date_is_not_treated_as_old():
    docs = [
        make_doc(
            "old.md",
            ["旧版正文"],
            title="差旅住宿标准（2024版）",
            date="2024-06-01",
            version="1",
        ),
        make_doc(
            "new.md",
            ["新版正文"],
            title="差旅住宿标准（2026版）",
            version="2",
        ),
    ]
    issues = issues_for(docs, "KB-STA-002")
    assert len(issues) == 1
    assert issues[0].document_id == "old.md"
    assert issues[0].evidence["newest"] == "new.md"


def test_version_family_does_not_merge_unrelated_model_numbers():
    for left, right in (
        ("5S管理规范", "6S管理规范"),
        ("ISO9001质量手册", "ISO27001质量手册"),
    ):
        docs = [
            make_doc("a.md", ["正文甲"], title=left, date="2024-01-01"),
            make_doc("b.md", ["正文乙"], title=right, date="2025-01-01"),
        ]
        assert issues_for(docs, "KB-STA-002") == [], (left, right)


def test_document_can_raise_multiple_stale_rules():
    doc = make_doc(
        "multi.md",
        ["正文"],
        date="2024-01-01",
        expires="2026-01-01",
        status="draft",
        review_by="2026-01-01",
        effective="2027-01-01",
    )
    rules = {i.rule_id for i in run([doc]) if i.category == "stale"}
    assert {"KB-STA-001", "KB-STA-003", "KB-STA-005", "KB-STA-006", "KB-STA-007"} <= rules
