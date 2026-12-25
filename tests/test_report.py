"""报告输出测试：JSON / HTML / fix-queue / SARIF。"""

from __future__ import annotations

import json

from kblint.models import (
    CATEGORIES,
    Issue,
    JudgeMeta,
    Report,
    RunStats,
    Severity,
    Status,
)
from kblint.report import render_fix_queue, render_html, to_json, to_sarif


def make_issue(
    rule_id: str = "KB-DUP-001",
    *,
    category: str = "duplicate",
    severity: Severity = Severity.MAJOR,
    status: Status = Status.CONFIRMED,
    message: str = "发现重复",
    suggestion: str = "",
    action: str = "",
    chunk_ids: list[str] | None = None,
    document_id: str | None = "doc-a.md",
    document_title: str | None = "文档A",
    evidence: dict | None = None,
    issue_id: str = "KB-DUP-001-001",
) -> Issue:
    return Issue(
        id=issue_id,
        rule_id=rule_id,
        category=category,
        severity=severity,
        status=status,
        message=message,
        suggestion=suggestion,
        action=action,
        chunk_ids=list(chunk_ids or []),
        document_id=document_id,
        document_title=document_title,
        evidence=dict(evidence or {}),
    )


def make_report(
    issues: list[Issue] | None = None,
    *,
    score: int = 100,
    category_scores: dict[str, int] | None = None,
    stats: RunStats | None = None,
    judge_meta: JudgeMeta | None = None,
    source_label: str = "files:docs",
    created_at: str = "2026-12-22T10:00:00",
    tool_version: str = "0.1.0",
) -> Report:
    issue_list = list(issues or [])
    if category_scores is None:
        category_scores = {category: 100 for category in CATEGORIES}
    if stats is None:
        severity_counts = {"critical": 0, "major": 0, "minor": 0}
        category_counts = {category: 0 for category in CATEGORIES}
        for issue in issue_list:
            severity_counts[issue.severity.value] += 1
            category_counts[issue.category] = category_counts.get(issue.category, 0) + 1
        stats = RunStats(
            documents=1,
            chunks=1,
            confirmed=sum(1 for i in issue_list if i.status == Status.CONFIRMED),
            unverified=sum(1 for i in issue_list if i.status == Status.UNVERIFIED),
            counts_by_severity=severity_counts,
            counts_by_category=category_counts,
        )
    return Report(
        tool_version=tool_version,
        source_label=source_label,
        created_at=created_at,
        score=score,
        category_scores=dict(category_scores),
        issues=issue_list,
        stats=stats,
        judge_meta=judge_meta or JudgeMeta(),
    )


def test_json_schema_version() -> None:
    report = make_report([make_issue(message="发现重复内容")])
    raw = to_json(report)
    parsed = json.loads(raw)
    assert parsed["schema_version"] == "1"
    assert "重复" in raw
    assert "\\u" not in raw
    assert '\n  "schema_version": "1"' in raw
    assert Report.model_validate_json(raw) == report


def test_html_is_single_file_offline_and_escapes_xss() -> None:
    confirmed = make_issue(
        message="发现重复内容 <script>alert(1)</script> {{ 7*7 }}",
        suggestion="删除重复块 <script>alert(1)</script>",
        evidence={
            "a": "<script>alert(1)</script> 原文",
            "b": "{{ 7*7 }} 对照",
            "note": "<img src=x onerror=alert(1)>",
        },
        document_title="<b>标题</b>",
        issue_id="KB-DUP-001-001",
    )
    unverified = make_issue(
        rule_id="KB-CON-001",
        category="conflict",
        status=Status.UNVERIFIED,
        message="疑似矛盾",
        issue_id="KB-CON-001-001",
        evidence={"a": "1 万元", "b": "2 万元"},
        document_id="doc-b.md",
        document_title="文档B",
    )
    report = make_report([confirmed, unverified], score=67)
    html = render_html(report)

    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "&lt;b&gt;标题&lt;/b&gt;" in html
    assert "<script src" not in html
    assert "http" not in html
    assert "67" in html
    assert "待复核" in html
    assert "已确认" in html
    assert "{{ 7*7 }}" in html
    assert "49" not in html


def test_html_shows_category_labels_and_severity_counts() -> None:
    report = make_report(
        [
            make_issue(severity=Severity.CRITICAL, issue_id="KB-SEN-001-001", message="身份证"),
            make_issue(severity=Severity.MAJOR, issue_id="KB-DUP-001-001"),
            make_issue(severity=Severity.MINOR, issue_id="KB-NOI-004-001", category="noise"),
        ],
        score=58,
    )
    html = render_html(report)
    for label in ["重复", "过期", "切块断裂", "编码噪声", "缺失元数据", "敏感信息", "矛盾候选"]:
        assert label in html
    for label in ["严重", "主要", "轻微"]:
        assert label in html
    assert "健康分" in html
    assert "58" in html


def test_html_shows_issue_details_location_suggestion_action() -> None:
    issue = make_issue(
        rule_id="KB-CHK-001",
        category="chunking",
        severity=Severity.MAJOR,
        message="表格跨块断裂",
        suggestion="按表格边界重新切块",
        action="re-chunk",
        chunk_ids=["doc-a.md#2", "doc-a.md#3"],
        document_id="doc-a.md",
        document_title="制度汇编",
    )
    html = render_html(make_report([issue]))
    assert "KB-CHK-001" in html
    assert "表格跨块断裂" in html
    assert "制度汇编" in html
    assert "doc-a.md#2" in html
    assert "doc-a.md#3" in html
    assert "按表格边界重新切块" in html
    assert "re-chunk" in html


def test_html_empty_report_renders() -> None:
    html = render_html(make_report([], score=100))
    assert "100" in html
    assert "未发现问题" in html
    assert "判官：未启用" in html
    assert "&lt;" not in html


def test_html_empty_kb_shows_warning_instead_of_healthy_copy() -> None:
    empty_stats = RunStats(
        documents=0,
        chunks=0,
        confirmed=0,
        unverified=0,
        counts_by_severity={"critical": 0, "major": 0, "minor": 0},
        counts_by_category={category: 0 for category in CATEGORIES},
    )
    report = make_report([], score=100, stats=empty_stats)
    html = render_html(report)
    assert "未发现任何文档（空知识库）" in html
    assert "知识库状态良好" not in html


def test_html_gate_panel_shows_pass_and_reasons() -> None:
    passing = make_report([], score=100).model_copy(
        update={"gate_passed": True, "gate_reasons": []}
    )
    html = render_html(passing)
    assert "门禁结论：通过" in html
    assert "gate-pass" in html

    failing = make_report([], score=100).model_copy(
        update={"gate_passed": False, "gate_reasons": ["未发现任何文档（fail_on_empty）"]}
    )
    html = render_html(failing)
    assert "门禁结论：未通过" in html
    assert "gate-fail" in html
    assert "未发现任何文档（fail_on_empty）" in html

    # 旧报告没有 gate 字段时不应渲染门禁面板。
    legacy = render_html(make_report([], score=100))
    assert "门禁结论" not in legacy


def test_html_judge_disabled_notice_counts_unverified_conflicts() -> None:
    conflict_one = make_issue(
        rule_id="KB-CON-001",
        category="conflict",
        status=Status.UNVERIFIED,
        issue_id="KB-CON-001-001",
        message="疑似矛盾一",
        evidence={"a": "1", "b": "2"},
    )
    conflict_two = make_issue(
        rule_id="KB-CON-001",
        category="conflict",
        status=Status.UNVERIFIED,
        issue_id="KB-CON-001-002",
        message="疑似矛盾二",
        evidence={"a": "3", "b": "4"},
    )
    other_unverified = make_issue(
        rule_id="KB-DUP-004",
        category="duplicate",
        status=Status.UNVERIFIED,
        issue_id="KB-DUP-004-001",
        message="疑似同义重复",
    )
    report = make_report([conflict_one, conflict_two, other_unverified])
    html = render_html(report)
    assert "判官：未启用，2 个矛盾候选待人工复核" in html


def test_html_judge_enabled_shows_model_and_stats() -> None:
    judge = JudgeMeta(
        enabled=True,
        model="qwen3:4b",
        prompt_version="v2",
        pairs_judged=5,
        pairs_failed=1,
        pairs_unreviewed=2,
        duration_s=3.2,
        cache_hits=4,
    )
    html = render_html(make_report([], judge_meta=judge))
    assert "判官：已启用" in html
    assert "模型 qwen3:4b" in html
    assert "耗时 3.2 秒" in html
    assert "已复核 5 对" in html
    assert "失败 1" in html
    assert "未复核 2" in html
    assert "缓存命中 4 次" in html
    assert "提示词版本 v2" in html


def test_html_truncated_candidates_notice() -> None:
    stats = RunStats(
        documents=2,
        chunks=5,
        counts_by_severity={"critical": 0, "major": 0, "minor": 0},
        counts_by_category={category: 0 for category in CATEGORIES},
        candidate_pairs_total=10,
        candidate_pairs_listed=7,
        candidate_pairs_truncated=3,
    )
    html = render_html(make_report([], stats=stats))
    assert "另有 3 对候选超出上限未列出" in html


def test_html_shows_conflict_snippets_side_by_side() -> None:
    issue = make_issue(
        rule_id="KB-CON-001",
        category="conflict",
        severity=Severity.CRITICAL,
        message="确认矛盾：100 ↔ 200",
        evidence={
            "a": "第一条金额为 100 元",
            "b": "第二条金额为 200 元",
            "a_value": "100",
            "b_value": "200",
            "judge_reason": "两处金额冲突",
        },
        issue_id="KB-CON-001-001",
    )
    html = render_html(make_report([issue]))
    assert "原文 A" in html
    assert "原文 B" in html
    assert html.index("原文 A") < html.index("原文 B")
    assert "第一条金额为 100 元" in html
    assert "第二条金额为 200 元" in html
    assert "两处金额冲突" in html
    assert "100" in html and "200" in html
    # 同义重复类候选会展示相似度，且不重复放进证据列表
    dup = make_issue(
        rule_id="KB-DUP-002",
        category="duplicate",
        message="疑似近重复",
        action="delete",
        evidence={"a": "原文一", "b": "原文二", "similarity": 0.91},
        issue_id="KB-DUP-002-001",
    )
    html = render_html(make_report([issue, dup]))
    assert "相似度：0.91" in html
    assert '<span class="ev-key">相似度</span>' not in html
    # 修复动作分布汇总
    assert "修复动作分布" in html
    assert "人工复核" in html
    assert "删除" in html


def test_html_issue_list_has_filter_controls_and_data_attributes() -> None:
    issue = make_issue(
        rule_id="KB-CHK-001",
        category="chunking",
        severity=Severity.MINOR,
        status=Status.UNVERIFIED,
        issue_id="KB-CHK-001-001",
        message="切块问题",
    )
    html = render_html(make_report([issue]))
    for marker in (
        'id="filter-category"',
        'id="filter-severity"',
        'id="filter-status"',
        'id="filter-search"',
        'data-filter="category"',
        'data-filter="severity"',
        'data-filter="status"',
        'id="filter-count"',
        "显示 1 / 1 条",
    ):
        assert marker in html
    assert (
        '<article class="issue sev-minor" data-category="chunking" '
        'data-severity="minor" data-status="unverified">'
    ) in html
    assert "<script>" in html
    assert "</script>" in html
    assert "<script src" not in html
    assert "http" not in html
    assert "49" not in html
    assert "innerHTML" not in html


def test_html_renders_evidence_text_as_escaped_snippet_block() -> None:
    issue = make_issue(
        rule_id="KB-DUP-001",
        category="duplicate",
        message="发现 2 个完全重复的文本块",
        chunk_ids=["doc-a.md#0", "doc-b.md#0"],
        evidence={"count": 2, "text": "<script>alert(1)</script> {{ 7*7 }} 原文"},
    )
    html = render_html(make_report([issue]))
    assert '<blockquote class="snippet snippet-quote">' in html
    assert "原文片段" in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; {{ 7*7 }} 原文" in html
    assert "<script>alert(1)</script>" not in html
    assert html.count("&lt;script&gt;alert(1)&lt;/script&gt;") == 1
    assert '<span class="ev-key">text</span>' not in html
    assert '<span class="ev-key">数量</span>' in html
    assert "49" not in html


def test_html_shows_sensitive_masked_matches() -> None:
    issue = make_issue(
        rule_id="KB-SEN-003",
        category="sensitive",
        severity=Severity.MAJOR,
        message="发现疑似手机号：138****5678",
        action="review",
        chunk_ids=["doc-a.md#0"],
        evidence={"matches": [{"kind": "phone", "masked": "138****5678"}], "count": 1},
        issue_id="KB-SEN-003-001",
    )
    html = render_html(make_report([issue]))
    assert "138****5678" in html
    assert "phone: 138****5678" in html
    assert '<span class="ev-key">命中内容</span>' in html
    assert '<span class="ev-key">数量</span>' in html
    assert "masked" not in html


def test_html_escapes_document_title_rule_fields_and_evidence_keys() -> None:
    issue = make_issue(
        rule_id="<script>rule()</script>",
        category="<b>cat</b>",
        message="正文",
        suggestion="<svg onload=alert(1)>",
        action="<b>review</b>",
        chunk_ids=["<x>#0"],
        document_id="<i>d</i>.md",
        document_title="<img src=x onerror=alert(1)>标题",
        evidence={"<script>k</script>": "<script>ev</script>"},
        issue_id="<u>id</u>",
    )
    html = render_html(make_report([issue]))
    for raw in [
        "<script>rule()</script>",
        "<img src=x onerror=alert(1)>",
        "<b>cat</b>",
        "<svg onload=alert(1)>",
        "<b>review</b>",
        "<x>#0",
        "<script>ev</script>",
        "<script>k</script>",
        "<u>id</u>",
        "<i>d</i>.md",
    ]:
        assert raw not in html
    assert "&lt;script&gt;rule()&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt;标题" in html


def test_render_html_is_deterministic() -> None:
    judge = JudgeMeta(enabled=True, model="qwen3:4b", pairs_judged=2, duration_s=1.5)
    report = make_report(
        [
            make_issue(issue_id="KB-DUP-001-001", evidence={"count": 2}),
            make_issue(
                rule_id="KB-CON-001",
                category="conflict",
                status=Status.UNVERIFIED,
                issue_id="KB-CON-001-001",
                message="疑似矛盾",
                evidence={"a": "1", "b": "2"},
            ),
        ],
        score=73,
        judge_meta=judge,
    )
    first = render_html(report)
    assert render_html(report) == first
    assert render_html(make_report(report.issues, score=73, judge_meta=judge)) == first
    assert render_fix_queue(report) == render_fix_queue(report)
    assert to_sarif(report) == to_sarif(report)


def test_fix_queue_grouped_by_document_with_actions() -> None:
    first = make_issue(
        rule_id="KB-CHK-001",
        category="chunking",
        message="表格被切断",
        action="re-chunk",
        issue_id="KB-CHK-001-001",
        document_id="a.md",
        document_title="文档A",
    )
    second = make_issue(
        rule_id="KB-DUP-001",
        category="duplicate",
        message="重复块",
        action="delete",
        issue_id="KB-DUP-001-001",
        document_id="a.md",
        document_title="文档A",
    )
    third = make_issue(
        rule_id="KB-CON-001",
        category="conflict",
        status=Status.UNVERIFIED,
        message="疑似矛盾",
        action="review",
        issue_id="KB-CON-001-001",
        document_id="b.md",
        document_title="文档B",
    )
    md = render_fix_queue(make_report([first, third, second], score=76))
    assert md.startswith("# 修复队列\n")
    assert "健康分 76" in md
    assert "共 3 条问题" in md
    assert "## 文档A" in md
    assert "## 文档B" in md
    assert md.index("## 文档A") < md.index("## 文档B")
    assert "- [re-chunk] #KB-CHK-001-001 表格被切断" in md
    assert "- [delete] #KB-DUP-001-001 重复块" in md
    assert "- [review] #KB-CON-001-001 疑似矛盾" in md
    assert md.index("#KB-CHK-001-001") < md.index("#KB-DUP-001-001")
    assert md.endswith("\n")
    assert not md.endswith("\n\n")


def test_fix_queue_default_actions_for_categories() -> None:
    cases = [
        ("duplicate", "delete"),
        ("stale", "delete"),
        ("chunking", "re-chunk"),
        ("noise", "re-ingest"),
        ("metadata", "re-ingest"),
        ("sensitive", "review"),
        ("conflict", "review"),
        ("unknown", "review"),
    ]
    issues = [
        make_issue(
            rule_id=f"KB-X-{index}",
            category=category,
            action="",
            issue_id=f"KB-X-{index}-001",
            message=f"问题{index}",
            document_id="d.md",
            document_title="文档D",
        )
        for index, (category, _) in enumerate(cases)
    ]
    override = make_issue(
        rule_id="KB-DUP-009",
        category="duplicate",
        action="review",
        issue_id="KB-DUP-009-001",
        message="覆盖动作",
        document_id="d.md",
        document_title="文档D",
    )
    md = render_fix_queue(make_report([*issues, override]))
    for index, (_, expected) in enumerate(cases):
        assert f"- [{expected}] #KB-X-{index}-001 问题{index}" in md
    assert "- [review] #KB-DUP-009-001 覆盖动作" in md


def test_fix_queue_document_heading_fallbacks() -> None:
    by_id = make_issue(issue_id="KB-DUP-001-001", message="仅有 id", document_id="id-only.md", document_title=None)
    empty_title = make_issue(issue_id="KB-DUP-001-002", message="空标题", document_id="id2.md", document_title="")
    neither = make_issue(issue_id="KB-DUP-001-003", message="无归属", document_id=None, document_title=None)
    md = render_fix_queue(make_report([by_id, empty_title, neither]))
    assert "## id-only.md" in md
    assert "## id2.md" in md
    assert "## 未归属文档" in md
    assert md.index("## id-only.md") < md.index("## id2.md") < md.index("## 未归属文档")


def test_fix_queue_flattens_multiline_document_heading() -> None:
    titled = make_issue(
        issue_id="KB-DUP-001-001",
        message="重复块",
        document_id="d.md",
        document_title="第一行标题\n## 注入标题\r\n第三行",
    )
    by_id = make_issue(
        issue_id="KB-DUP-001-002",
        message="无标题",
        document_id="bad\nid.md",
        document_title=None,
    )
    md = render_fix_queue(make_report([titled, by_id]))
    assert "## 第一行标题 ## 注入标题 第三行（d.md）\n" in md
    assert "## bad id.md\n" in md
    for line in md.splitlines():
        assert line == "## 第一行标题 ## 注入标题 第三行" or not line.startswith(
            "## 注入标题"
        )


def test_fix_queue_empty_report() -> None:
    md = render_fix_queue(make_report([], score=100))
    assert md.startswith("# 修复队列\n")
    assert "健康分 100" in md
    assert "共 0 条问题" in md
    assert "## " not in md
    assert md.endswith("\n")


def test_fix_queue_includes_gate_summary_and_empty_kb_notice() -> None:
    empty_stats = RunStats(
        documents=0,
        chunks=0,
        confirmed=0,
        unverified=0,
        counts_by_severity={"critical": 0, "major": 0, "minor": 0},
        counts_by_category={category: 0 for category in CATEGORIES},
    )
    report = make_report([], score=100, stats=empty_stats).model_copy(
        update={
            "gate_passed": False,
            "gate_reasons": ["未发现任何文档", "多行\n原因"],
        }
    )
    md = render_fix_queue(report)
    assert "> 门禁：未通过" in md
    assert "> - 未发现任何文档" in md
    assert "> - 多行 原因" in md
    assert "空知识库" in md

    passing = make_report([], score=100).model_copy(
        update={"gate_passed": True, "gate_reasons": []}
    )
    assert "> 门禁：通过" in render_fix_queue(passing)


def test_sarif_shape_and_levels() -> None:
    critical = make_issue(
        rule_id="KB-SEN-001",
        category="sensitive",
        severity=Severity.CRITICAL,
        issue_id="KB-SEN-001-001",
        message="发现疑似身份证号",
        chunk_ids=["doc-a.md#0"],
    )
    major = make_issue(
        rule_id="KB-DUP-001",
        category="duplicate",
        severity=Severity.MAJOR,
        issue_id="KB-DUP-001-001",
        message="重复块一",
    )
    major_same_rule = make_issue(
        rule_id="KB-DUP-001",
        category="duplicate",
        severity=Severity.MAJOR,
        issue_id="KB-DUP-001-002",
        message="重复块二",
    )
    minor = make_issue(
        rule_id="KB-NOI-004",
        category="noise",
        severity=Severity.MINOR,
        issue_id="KB-NOI-004-001",
        message="标点混用",
    )
    dismissed = make_issue(
        rule_id="KB-STA-001",
        category="stale",
        severity=Severity.MAJOR,
        status=Status.DISMISSED,
        issue_id="KB-STA-001-001",
        message="已忽略",
    )
    report = make_report([critical, major, dismissed, major_same_rule, minor])
    sarif = to_sarif(report)

    assert sarif["$schema"] == "https://json.schemastore.org/sarif-2.1.0.json"
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"]) == 1
    run = sarif["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "kblint"
    assert driver["version"] == "0.1.0"

    results = run["results"]
    assert len(results) == 4
    assert all(result["ruleId"] != "KB-STA-001" for result in results)
    by_message = {result["message"]["text"]: result for result in results}
    assert by_message["发现疑似身份证号"]["level"] == "error"
    assert by_message["重复块一"]["level"] == "warning"
    assert by_message["重复块二"]["level"] == "warning"
    assert by_message["标点混用"]["level"] == "note"
    assert [result["message"]["text"] for result in results] == [
        "发现疑似身份证号",
        "重复块一",
        "重复块二",
        "标点混用",
    ]
    uri = results[0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
    assert uri == "doc-a.md"

    rules = driver["rules"]
    assert [rule["id"] for rule in rules] == ["KB-SEN-001", "KB-DUP-001", "KB-NOI-004"]
    assert all(rule["shortDescription"]["text"] for rule in rules)
    assert rules[1]["shortDescription"]["text"] == "精确重复块"


def test_sarif_uri_falls_back_to_first_chunk_id_then_empty() -> None:
    from_chunk = make_issue(
        issue_id="KB-DUP-001-001",
        document_id=None,
        document_title=None,
        chunk_ids=["chunk-1", "chunk-2"],
        message="无文档 id",
    )
    from_unknown = make_issue(
        issue_id="KB-DUP-001-002",
        document_id="",
        document_title=None,
        chunk_ids=[],
        message="无任何定位",
    )
    report = make_report([from_chunk, from_unknown])
    results = to_sarif(report)["runs"][0]["results"]
    uris = [result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for result in results]
    assert uris == ["chunk-1", ""]


def test_sarif_uri_percent_encodes_non_ascii_and_spaces() -> None:
    chinese = make_issue(
        rule_id="KB-MET-001",
        category="metadata",
        document_id="报销常见问题 FAQ.md",
        document_title="报销常见问题 FAQ",
        issue_id="KB-MET-001-001",
        message="缺少元数据字段",
    )
    from_chunk = make_issue(
        rule_id="KB-DUP-001",
        issue_id="KB-DUP-001-001",
        document_id=None,
        chunk_ids=["差旅 制度.md#0"],
        message="重复块",
    )
    results = to_sarif(make_report([chinese, from_chunk]))["runs"][0]["results"]
    uris = [
        result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
        for result in results
    ]
    assert uris == [
        "%E6%8A%A5%E9%94%80%E5%B8%B8%E8%A7%81%E9%97%AE%E9%A2%98%20FAQ.md",
        "%E5%B7%AE%E6%97%85%20%E5%88%B6%E5%BA%A6.md%230",
    ]


def test_sarif_empty_report() -> None:
    sarif = to_sarif(make_report([], score=100))
    assert sarif == {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": "kblint", "version": "0.1.0", "rules": []}},
                "results": [],
            }
        ],
    }


def test_sarif_unknown_rule_falls_back_to_rule_id_description() -> None:
    issue = make_issue(rule_id="KB-CUSTOM-999", issue_id="KB-CUSTOM-999-001", message="自定义规则")
    rules = to_sarif(make_report([issue]))["runs"][0]["tool"]["driver"]["rules"]
    assert rules == [
        {"id": "KB-CUSTOM-999", "shortDescription": {"text": "KB-CUSTOM-999"}}
    ]
