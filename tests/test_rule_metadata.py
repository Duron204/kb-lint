from datetime import date

from helpers import make_doc

from kblint.config import KblintConfig, RuleOptions, SourceConfig
from kblint.models import Chunk, Document, Severity
from kblint.rules import ALL_RULES, RuleContext, run_deterministic_rules
from kblint.rules.metadata import METADATA_RULES, rule_missing_metadata

NOW = date(2026, 12, 22)

ALL_RULE_IDS = [
    "KB-DUP-001",
    "KB-DUP-002",
    "KB-DUP-003",
    "KB-STA-001",
    "KB-STA-002",
    "KB-STA-003",
    "KB-STA-004",
    "KB-STA-005",
    "KB-STA-006",
    "KB-STA-007",
    "KB-CHK-001",
    "KB-CHK-002",
    "KB-CHK-003",
    "KB-CHK-004",
    "KB-NOI-001",
    "KB-NOI-002",
    "KB-NOI-003",
    "KB-NOI-004",
    "KB-MET-001",
    "KB-SEN-001",
    "KB-SEN-002",
    "KB-SEN-003",
    "KB-SEN-004",
]


def run(docs, **cfg_kw):
    cfg = KblintConfig(**cfg_kw)
    return run_deterministic_rules(docs, RuleOptions(), cfg, NOW)


def met_issues(docs, **cfg_kw):
    return [i for i in run(docs, **cfg_kw) if i.rule_id == "KB-MET-001"]


def test_missing_title_and_source_flagged():
    doc = make_doc("a.md", ["正文"], title=None)
    issues = met_issues([doc])
    assert len(issues) == 1
    issue = issues[0]
    assert issue.category == "metadata"
    assert issue.severity is Severity.MINOR
    assert issue.action == "re-ingest"
    assert issue.document_id == "a.md"
    assert issue.document_title is None
    assert issue.chunk_ids == []
    assert issue.evidence == {"missing": ["title", "source"]}
    assert issue.message == "缺少元数据字段：title、source"
    assert issue.suggestion == "补充 frontmatter / payload 元数据后重新入库"
    assert issue.id == "KB-MET-001-001"


def test_complete_required_fields_no_issue():
    assert met_issues([make_doc("a.md", ["正文"], available_fields=["document_id"])]) == []

    assert met_issues([make_doc("b.md", ["正文"], source="wiki")]) == []

    assert (
        met_issues([make_doc("e.md", ["正文"], title=None, available_fields=[])]) == []
    )


def test_dify_like_available_fields_uses_chunk_date():
    doc = make_doc(
        "dify.md", ["正文"], title="制度", available_fields=["document_id", "title", "date"]
    )
    issues = met_issues([doc])
    assert len(issues) == 1
    assert issues[0].evidence == {"missing": ["date"]}

    doc.chunks[0].date = "2026-01-01"
    assert met_issues([doc]) == []


def test_qdrant_like_available_fields_and_page_zero():
    doc = make_doc("q.md", ["正文"], available_fields=["document_id", "text", "page"])
    issues = met_issues([doc])
    assert len(issues) == 1
    assert issues[0].evidence == {"missing": ["page"]}

    doc.chunks[0].page = 0
    assert met_issues([doc]) == []


def test_config_source_required_metadata():
    required = SourceConfig(type="files", required_metadata=["department"])
    with_dept = make_doc(
        "a.md", ["正文"], available_fields=["document_id"], department="人事部"
    )
    assert met_issues([with_dept], source=required) == []

    without = make_doc("b.md", ["正文"], available_fields=["document_id"])
    issues = met_issues([without], source=required)
    assert len(issues) == 1
    assert issues[0].evidence == {"missing": ["department"]}


def test_required_fields_dedup_preserves_order():
    source = SourceConfig(
        type="files", required_metadata=["department", "title", "department"]
    )
    doc = make_doc(
        "a.md",
        ["正文"],
        title=None,
        available_fields=["document_id", "title", "source"],
        department="研发部",
    )
    issues = met_issues([doc], source=source)
    assert len(issues) == 1
    assert issues[0].evidence == {"missing": ["title", "source"]}

    doc2 = make_doc(
        "b.md", ["正文"], title=None, available_fields=["document_id", "title", "source"]
    )
    issues2 = met_issues([doc2], source=source)
    assert len(issues2) == 1
    assert issues2[0].evidence == {"missing": ["title", "source", "department"]}


def test_metadata_fallback_and_empty_values():
    fallback = make_doc(
        "a.md", ["正文"], available_fields=["document_id", "department"], department="研发部"
    )
    assert met_issues([fallback]) == []

    section_doc = make_doc(
        "c.md", ["正文"], available_fields=["document_id", "section"], section="一、"
    )
    assert section_doc.chunks[0].section is None
    assert met_issues([section_doc]) == []

    for empty in ("", "   ", None):
        doc = make_doc(
            "b.md",
            ["正文"],
            available_fields=["document_id", "department"],
            department=empty,
        )
        issues = met_issues([doc])
        assert len(issues) == 1
        assert issues[0].evidence == {"missing": ["department"]}


def test_chunk_attribute_counts_as_present():
    doc = Document(
        id="c.md",
        title=None,
        text="正文",
        chunks=[
            Chunk(id="c.md#0", document_id="c.md", text="正文"),
            Chunk(
                id="c.md#1",
                document_id="c.md",
                text="正文二",
                source="upload",
                section="一、",
            ),
        ],
        metadata={},
        available_fields=["document_id", "source", "section", "url"],
    )
    issues = met_issues([doc])
    assert len(issues) == 1
    assert issues[0].evidence == {"missing": ["url"]}


def test_document_title_counts_for_title_field():
    doc = Document(
        id="t.md",
        title="制度标题",
        text="正文",
        chunks=[Chunk(id="t.md#0", document_id="t.md", text="正文", title=None)],
        metadata={},
        available_fields=["document_id", "title"],
    )
    assert met_issues([doc]) == []

    doc.title = None
    issues = met_issues([doc])
    assert len(issues) == 1
    assert issues[0].evidence == {"missing": ["title"]}


def test_text_and_document_id_presence():
    blank_text = Document(
        id="x.md",
        title="标题",
        text="   ",
        chunks=[Chunk(id="x.md#0", document_id="x.md", text=" \n ")],
        metadata={},
        available_fields=["document_id", "text"],
    )
    issues = met_issues([blank_text])
    assert len(issues) == 1
    assert issues[0].evidence == {"missing": ["text"]}

    no_chunks = Document(
        id="y.md",
        title="标题",
        text="",
        chunks=[],
        metadata={},
        available_fields=["document_id", "text"],
    )
    no_chunk_issues = met_issues([no_chunks])
    assert len(no_chunk_issues) == 1
    assert no_chunk_issues[0].evidence == {"missing": ["text"]}

    chunk_has_text = Document(
        id="z.md",
        title="标题",
        text="",
        chunks=[Chunk(id="z.md#0", document_id="z.md", text="正文")],
        metadata={},
        available_fields=["document_id", "text"],
    )
    assert met_issues([chunk_has_text]) == []

    blank_id = Document(
        id="   ",
        title="标题",
        text="正文",
        chunks=[Chunk(id="blank#0", document_id="   ", text="正文")],
        metadata={},
        available_fields=["document_id"],
    )
    id_issues = met_issues([blank_id])
    assert len(id_issues) == 1
    assert id_issues[0].evidence == {"missing": ["document_id"]}


def test_one_issue_per_document_lists_all_missing_fields():
    docs = [
        make_doc("a.md", ["正文"], title=None),
        make_doc("b.md", ["正文"], title=None, source="x"),
    ]
    issues = met_issues(docs)
    assert len(issues) == 2
    assert issues[0].document_id == "a.md"
    assert issues[0].evidence == {"missing": ["title", "source"]}
    assert issues[1].document_id == "b.md"
    assert issues[1].evidence == {"missing": ["title"]}
    assert [i.id for i in issues] == ["KB-MET-001-001", "KB-MET-001-002"]


def test_rule_handles_config_none():
    doc = make_doc("a.md", ["正文"], title=None)
    ctx = RuleContext(
        documents=[doc], chunks=list(doc.chunks), options=RuleOptions(), now=NOW, config=None
    )
    issues = rule_missing_metadata(ctx)
    assert len(issues) == 1
    assert issues[0].evidence == {"missing": ["title", "source"]}


def test_met_disable_and_severity_override():
    docs = [make_doc("a.md", ["正文"], title=None)]
    off = run(docs, disable=["KB-MET-001"])
    assert not any(i.rule_id == "KB-MET-001" for i in off)

    over = run(docs, severity={"KB-MET-001": "major"})
    met = [i for i in over if i.rule_id == "KB-MET-001"]
    assert met and all(i.severity is Severity.MAJOR for i in met)


def test_metadata_rules_do_not_mutate_inputs():
    docs = [make_doc("a.md", ["正文"], title=None), make_doc("b.md", ["正文"])]
    before = [doc.model_dump() for doc in docs]
    run(docs)
    assert [doc.model_dump() for doc in docs] == before


def test_metadata_rules_registered():
    assert [spec.rule_id for spec in METADATA_RULES] == ["KB-MET-001"]
    spec = METADATA_RULES[0]
    assert spec.category == "metadata"
    assert spec.default_severity is Severity.MINOR
    assert [s.rule_id for s in ALL_RULES if s.category == "metadata"] == ["KB-MET-001"]
    assert [s.rule_id for s in ALL_RULES] == ALL_RULE_IDS
