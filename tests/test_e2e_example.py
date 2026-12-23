"""端到端冒烟测试：示例知识库 examples/dirty-kb 与 chunks.jsonl 应覆盖全部 7 类缺陷。"""

from pathlib import Path

from kblint.config import KblintConfig, SourceConfig
from kblint.connectors.files import FilesConnector
from kblint.models import Status
from kblint.pipeline import run_check
from kblint.report import render_html

ROOT = Path(__file__).resolve().parents[1]
PLAIN_DIR = ROOT / "examples" / "dirty-kb"
CHUNKS_DIR = ROOT / "examples" / "dirty-kb-chunks"

ALL_CATEGORIES = {
    "duplicate",
    "stale",
    "chunking",
    "noise",
    "metadata",
    "sensitive",
    "conflict",
}

RAW_SENSITIVE_VALUES = (
    "11010519491231002X",
    "6222020200112233446",
    "13800138000",
    "zhangsan@example.com",
)


def _run(directory: Path, source_label: str):
    cfg = KblintConfig(source=SourceConfig(type="files", path=str(directory)))
    return run_check(
        FilesConnector(directory).fetch(),
        cfg,
        judge=None,
        source_label=source_label,
    )


def test_dirty_example_hits_all_seven_categories():
    report = _run(PLAIN_DIR, "files:examples/dirty-kb")

    assert {issue.category for issue in report.issues} >= ALL_CATEGORIES
    assert report.score < 100
    assert report.stats.candidate_pairs_total >= 1
    assert any(
        issue.rule_id == "KB-CON-001" and issue.status == Status.UNVERIFIED
        for issue in report.issues
    )


def test_chunks_jsonl_example_runs():
    report = _run(CHUNKS_DIR, "files:examples/dirty-kb-chunks")

    assert {issue.category for issue in report.issues} >= ALL_CATEGORIES
    assert report.score < 100
    assert report.stats.candidate_pairs_total >= 1
    assert any(
        issue.rule_id == "KB-CON-001" and issue.status == Status.UNVERIFIED
        for issue in report.issues
    )
    version_issues = [
        issue
        for issue in report.issues
        if issue.rule_id == "KB-STA-002"
        and issue.document_id == "travel-policy-2024"
        and issue.evidence.get("newest") == "travel-policy-2025"
    ]
    assert version_issues


def test_dirty_example_hits_named_rules_and_blank_title():
    docs = FilesConnector(PLAIN_DIR).fetch()
    titles = {doc.id: doc.title for doc in docs}
    assert titles["培训手册.md"] is None

    cfg = KblintConfig(source=SourceConfig(type="files", path=str(PLAIN_DIR)))
    report = run_check(
        docs,
        cfg,
        judge=None,
        source_label="files:examples/dirty-kb",
    )
    rule_ids = {issue.rule_id for issue in report.issues}
    assert {
        "KB-DUP-001",
        "KB-STA-002",
        "KB-CHK-001",
        "KB-NOI-001",
        "KB-NOI-002",
        "KB-MET-001",
        "KB-SEN-001",
        "KB-SEN-002",
        "KB-SEN-003",
        "KB-SEN-004",
        "KB-CON-001",
    } <= rule_ids

    for issue in report.issues:
        if issue.rule_id.startswith("KB-SEN-"):
            serialized = issue.message + str(issue.evidence)
            for raw in RAW_SENSITIVE_VALUES:
                assert raw not in serialized


def test_dirty_example_html_renders_original_snippets():
    report = _run(PLAIN_DIR, "files:examples/dirty-kb")
    snippets = [
        issue.evidence["text"]
        for issue in report.issues
        if isinstance(issue.evidence.get("text"), str)
    ]
    assert snippets
    assert all(len(text) <= 161 for text in snippets)
    assert all(
        "text" not in issue.evidence
        for issue in report.issues
        if issue.category == "sensitive"
    )
    html = render_html(report)
    assert '<blockquote class="snippet snippet-quote">' in html
    assert "原文片段" in html
    assert "http" not in html
    assert "11010519491231002X" not in html
    assert "110***********002X" in html
    assert "<script src" not in html
