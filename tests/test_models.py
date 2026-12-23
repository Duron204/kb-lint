from kblint.models import (
    CATEGORIES,
    SCHEMA_VERSION,
    Candidate,
    Chunk,
    Document,
    Issue,
    JudgeMeta,
    Report,
    RunStats,
    Severity,
    Status,
)


def test_issue_defaults_to_confirmed():
    i = Issue(rule_id="KB-DUP-001", category="duplicate", severity=Severity.MAJOR, message="重复")
    assert i.status == Status.CONFIRMED and i.id == "" and i.chunk_ids == []


def test_document_and_chunk_roundtrip():
    c = Chunk(id="a.md#0", document_id="a.md", text="正文", title="制度")
    d = Document(id="a.md", title="制度", text="正文", chunks=[c],
                 metadata={"version": "2025"}, available_fields=["document_id", "title"])
    assert Document.model_validate(d.model_dump()) == d


def test_report_json_roundtrip_keeps_chinese():
    r = Report(tool_version="0.1.0", source_label="files:docs", created_at="2026-12-22T10:00:00",
               score=100, category_scores={"duplicate": 100}, issues=[], stats=RunStats(),
               judge_meta=JudgeMeta())
    raw = r.model_dump_json()
    assert "files:docs" in raw and Report.model_validate_json(raw).score == 100


def test_shared_constants():
    assert SCHEMA_VERSION == "1"
    assert CATEGORIES == ["duplicate", "stale", "chunking", "noise", "metadata", "sensitive", "conflict"]


def test_model_defaults():
    c = Candidate(kind="conflict", a_chunk_id="a.md#0", b_chunk_id="b.md#0", a_snippet="甲", b_snippet="乙")
    assert c.a_value == "" and c.b_value == "" and c.similarity == 0.0
    assert c.involves_amount_or_date is False

    j = JudgeMeta()
    assert j.enabled is False and j.model is None and j.prompt_version == "v1"
    assert j.pairs_judged == 0 and j.pairs_failed == 0 and j.pairs_unreviewed == 0
    assert j.duration_s == 0.0 and j.cache_hits == 0

    s = RunStats()
    assert s.documents == 0 and s.chunks == 0 and s.confirmed == 0 and s.unverified == 0
    assert s.counts_by_severity == {} and s.counts_by_category == {}
    assert s.candidate_pairs_total == 0 and s.candidate_pairs_listed == 0 and s.candidate_pairs_truncated == 0

    r = Report(tool_version="0.1.0", source_label="files:docs", created_at="2026-12-22T10:00:00",
               score=100, stats=RunStats(), judge_meta=JudgeMeta())
    assert r.schema_version == "1"
    assert r.confirmed_penalty == 0.0 and r.unverified_penalty == 0.0
    assert r.category_scores == {} and r.issues == []


def test_document_title_is_optional():
    d = Document(id="a.md", text="正文")
    assert d.title is None and d.chunks == [] and d.metadata == {} and d.available_fields == []


def test_issue_enums_serialize_to_values():
    i = Issue(rule_id="KB-DUP-001", category="duplicate", severity=Severity.MAJOR,
              status=Status.UNVERIFIED, message="重复")
    data = i.model_dump(mode="json")
    assert data["severity"] == "major" and data["status"] == "unverified"
