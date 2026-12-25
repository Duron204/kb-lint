"""流水线集成测试：问题状态、两个上限、判官复核、过期建议与计分组装。"""

from collections import deque
from datetime import date, datetime

import pytest
from helpers import make_doc

import kblint
from kblint.config import KblintConfig
from kblint.judge.base import Judge, JudgeResult, JudgeUnavailableError
from kblint.models import CATEGORIES, Candidate, Severity, Status
from kblint.pipeline import run_check
from kblint.scoring import score_issues


class FakeJudge:
    """实现 Judge Protocol 的假判官：按队列或 kind 返回预设结果并记录调用。"""

    def __init__(
        self,
        results=None,
        *,
        by_kind=None,
        default_result=None,
        model: str = "fake",
        prompt_version: str = "v2",
        max_pairs: int = 100,
        cache_hits: int = 0,
        ready_error: Exception | None = None,
    ) -> None:
        self.model = model
        self.prompt_version = prompt_version
        self.max_pairs = max_pairs
        self.cache_hits = cache_hits
        self.ready_error = ready_error
        self.calls: list[tuple[str, str, str]] = []
        self.ready_calls = 0
        self._results = deque(results or [])
        self._by_kind = {kind: deque(items) for kind, items in (by_kind or {}).items()}
        self._default_result = default_result

    def check_ready(self) -> None:
        self.ready_calls += 1
        if self.ready_error is not None:
            raise self.ready_error

    def review(self, kind: str, a_text: str, b_text: str) -> JudgeResult | None:
        self.calls.append((kind, a_text, b_text))
        queue = self._by_kind.get(kind)
        if queue:
            return queue.popleft()
        if self._results:
            return self._results.popleft()
        return self._default_result


FILLERS = (
    "本条款适用于研发部门员工在成都本地出差期间的酒店费用报销。",
    "本办法由财务处负责解释，自发布之日起在华东区域各分支机构施行。",
    "相关流程需经直属主管审批后提交人力资源部备案存档。",
    "特殊情况下须提前三个工作日向行政管理部门提出书面申请。",
    "各部门可根据实际业务需要制定实施细则并报备综合办公室。",
    "本规定未尽事宜按照公司现行财务管理制度及国家有关法规执行。",
)

CONFLICT_A_TEXT = f"住宿报销上限 800 元/晚。{FILLERS[0]}"
CONFLICT_B_TEXT = f"住宿报销上限 1500 元/晚。{FILLERS[1]}"
CONFLICT_A_SNIPPET = "住宿报销上限 800 元/晚"
CONFLICT_B_SNIPPET = "住宿报销上限 1500 元/晚"

PARAPHRASE_TEXTS = {
    "a": "员工请假需提前向直属主管提交书面申请，并在获批后将申请单交至人事部门备案留存。",
    "b": "员工请假需提前向直属主管提交书面申请，并在批准后将申请单交到人事部门备案留存备查。",
    "c": "出差人员应当在出发前通过内部系统预订往返交通票据并保留电子行程单以备查验。",
    "d": "出差人员应在出发之前通过内部系统预订往返交通票据并保存电子行程单以供查验。",
}

STALE_OLD_TEXTS = (
    "旧版制度规定员工出差住宿由公司统一安排，个人无需自行预订酒店。",
    "员工请假须提前向直属主管提交书面申请并说明事由，经批准后方可休假。",
)
STALE_NEW_TEXTS = (
    "请假员工需事先向直属主管递交申请材料并说明原因，获批准后方能开始休假。",
    "新版办法要求员工出差通过线上平台自行预订住宿并按时提交报销材料备查。",
)
STALE_NOW = date(2025, 12, 22)
STALE_ORIGINAL_SUGGESTION = (
    "确认最新版本内容完整后删除旧版本，或将其标记为已废止，避免检索命中过期内容"
)


def conflict_doc(doc_id: str, amount: str, filler: str):
    return make_doc(
        doc_id,
        [f"住宿报销上限 {amount} 元/晚。{filler}"],
        available_fields=[],
    )


def conflict_docs():
    return [
        make_doc("travel-a.md", [CONFLICT_A_TEXT], available_fields=[]),
        make_doc("travel-b.md", [CONFLICT_B_TEXT], available_fields=[]),
    ]


def multiple_conflict_docs(count: int):
    """1 个 800 元块 + count 个 1500 元块，恰好产生 count 个矛盾候选。"""
    docs = [conflict_doc("travel-a.md", "800", FILLERS[0])]
    for index in range(count):
        letter = chr(ord("b") + index)
        docs.append(conflict_doc(f"travel-{letter}.md", "1500", FILLERS[index + 1]))
    return docs


def paraphrase_pair_docs():
    return [
        make_doc(f"handbook-{key}.md", [PARAPHRASE_TEXTS[key]], available_fields=[])
        for key in ("a", "b")
    ]


def paraphrase_docs():
    return [
        make_doc(f"handbook-{key}.md", [text], available_fields=[])
        for key, text in PARAPHRASE_TEXTS.items()
    ]


def stale_docs(old_texts=STALE_OLD_TEXTS, new_texts=STALE_NEW_TEXTS):
    return [
        make_doc(
            "travel-policy-2024.md",
            list(old_texts),
            title="差旅报销制度（2024）",
            available_fields=[],
            date="2025-01-01",
            version="2024",
        ),
        make_doc(
            "travel-policy-2025.md",
            list(new_texts),
            title="差旅报销制度（2025）",
            available_fields=[],
            date="2025-06-01",
            version="2025",
        ),
    ]


def test_fake_judge_implements_protocol():
    assert isinstance(FakeJudge(), Judge)


def test_no_judge_conflict_candidates_are_unverified():
    report = run_check(conflict_docs(), KblintConfig(), judge=None, source_label="files:test")
    issues = [issue for issue in report.issues if issue.rule_id == "KB-CON-001"]
    assert len(issues) == 1
    issue = issues[0]
    assert issue.status == Status.UNVERIFIED
    assert issue.severity == Severity.MAJOR
    assert issue.category == "conflict"
    assert issue.action == "review"
    assert issue.message == "疑似矛盾（待复核）：800 ↔ 1500"
    assert issue.suggestion == ""
    assert issue.chunk_ids == ["travel-a.md#0", "travel-b.md#0"]
    assert issue.document_id == "travel-a.md"
    assert issue.document_title == "travel-a"
    assert issue.evidence == {"a": CONFLICT_A_SNIPPET, "b": CONFLICT_B_SNIPPET}
    assert issue.id == "KB-CON-001-001"
    assert all(i.rule_id != "KB-DUP-004" for i in report.issues)
    assert report.judge_meta.enabled is False
    assert report.judge_meta.model is None
    assert report.judge_meta.prompt_version == "v1"
    assert report.judge_meta.pairs_judged == 0
    assert report.judge_meta.pairs_failed == 0
    assert report.judge_meta.pairs_unreviewed == 0
    assert report.judge_meta.duration_s == 0.0
    assert report.judge_meta.cache_hits == 0
    assert report.stats.candidate_pairs_total == 1
    assert report.stats.candidate_pairs_listed == 1
    assert report.stats.candidate_pairs_truncated == 0


def test_judge_conflict_becomes_confirmed_critical():
    judge = FakeJudge(
        [
            JudgeResult(
                verdict="conflict",
                reason="两处金额不一致",
                suggestion="统一为 1500 元/晚",
            )
        ]
    )
    report = run_check(conflict_docs(), KblintConfig(), judge, source_label="files:test")
    issues = [issue for issue in report.issues if issue.rule_id == "KB-CON-001"]
    assert len(issues) == 1
    issue = issues[0]
    assert issue.status == Status.CONFIRMED
    assert issue.severity == Severity.CRITICAL
    assert issue.category == "conflict"
    assert issue.action == "review"
    assert issue.message == "确认矛盾：800 ↔ 1500"
    assert issue.suggestion == "统一为 1500 元/晚"
    assert issue.chunk_ids == ["travel-a.md#0", "travel-b.md#0"]
    assert issue.document_id == "travel-a.md"
    assert issue.document_title == "travel-a"
    assert issue.evidence == {
        "a": CONFLICT_A_SNIPPET,
        "b": CONFLICT_B_SNIPPET,
        "a_value": "800",
        "b_value": "1500",
        "judge_reason": "两处金额不一致",
    }
    assert issue.id == "KB-CON-001-001"
    assert judge.calls == [("conflict", CONFLICT_A_SNIPPET, CONFLICT_B_SNIPPET)]
    assert judge.ready_calls == 1
    assert report.issues == issues
    assert report.judge_meta.enabled is True
    assert report.judge_meta.model == "fake"
    assert report.judge_meta.prompt_version == "v2"
    assert report.judge_meta.pairs_judged == 1
    assert report.judge_meta.pairs_failed == 0
    assert report.judge_meta.pairs_unreviewed == 0
    assert report.stats.confirmed == 1
    assert report.stats.unverified == 0


def test_judge_conflict_without_amount_or_date_is_major(monkeypatch):
    candidate = Candidate(
        kind="conflict",
        a_chunk_id="travel-a.md#0",
        b_chunk_id="travel-b.md#0",
        a_snippet="旧口径说明甲",
        b_snippet="新口径说明乙",
        a_value="甲",
        b_value="乙",
        similarity=0.9,
        involves_amount_or_date=False,
    )
    monkeypatch.setattr(
        "kblint.pipeline.find_conflict_candidates",
        lambda documents, options: [candidate],
    )
    judge = FakeJudge([JudgeResult(verdict="conflict", reason="互相矛盾")])
    report = run_check(conflict_docs(), KblintConfig(), judge, source_label="files:test")
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-CON-001")
    assert issue.status == Status.CONFIRMED
    assert issue.severity == Severity.MAJOR
    assert issue.message == "确认矛盾：甲 ↔ 乙"
    assert judge.calls == [("conflict", "旧口径说明甲", "新口径说明乙")]


def test_judge_consistent_is_dismissed_not_in_issues():
    judge = FakeJudge([JudgeResult(verdict="consistent", reason="表述不同但含义等价")])
    report = run_check(conflict_docs(), KblintConfig(), judge, source_label="files:test")
    assert [issue for issue in report.issues if issue.rule_id == "KB-CON-001"] == []
    assert all(issue.status != Status.DISMISSED for issue in report.issues)
    assert report.judge_meta.pairs_judged == 1
    assert report.judge_meta.pairs_failed == 0
    assert report.judge_meta.pairs_unreviewed == 0
    assert report.stats.confirmed == 0
    assert report.stats.unverified == 0
    assert report.score == 100


def test_judge_unclear_or_failed_is_unverified_and_counted():
    unclear_judge = FakeJudge([JudgeResult(verdict="unclear", reason="上下文不足")])
    report = run_check(conflict_docs(), KblintConfig(), unclear_judge, source_label="files:test")
    issues = [issue for issue in report.issues if issue.rule_id == "KB-CON-001"]
    assert len(issues) == 1
    issue = issues[0]
    assert issue.status == Status.UNVERIFIED
    assert issue.severity == Severity.MAJOR
    assert issue.action == "review"
    assert issue.message == "疑似矛盾（待复核）：800 ↔ 1500"
    assert issue.evidence == {
        "a": CONFLICT_A_SNIPPET,
        "b": CONFLICT_B_SNIPPET,
        "judge_reason": "上下文不足",
    }
    assert report.judge_meta.pairs_judged == 1
    assert report.judge_meta.pairs_failed == 0
    assert report.judge_meta.pairs_unreviewed == 0
    assert report.score == 99

    failed_judge = FakeJudge([None])
    report = run_check(conflict_docs(), KblintConfig(), failed_judge, source_label="files:test")
    issues = [issue for issue in report.issues if issue.rule_id == "KB-CON-001"]
    assert len(issues) == 1
    issue = issues[0]
    assert issue.status == Status.UNVERIFIED
    assert issue.severity == Severity.MAJOR
    assert issue.evidence == {"a": CONFLICT_A_SNIPPET, "b": CONFLICT_B_SNIPPET}
    assert "judge_reason" not in issue.evidence
    assert report.judge_meta.pairs_judged == 0
    assert report.judge_meta.pairs_failed == 1
    assert report.judge_meta.pairs_unreviewed == 0
    assert report.score == 99


def test_pairs_judged_counts_unclear_verdict():
    judge = FakeJudge([JudgeResult(verdict="unclear", reason="信息不足")])
    report = run_check(conflict_docs(), KblintConfig(), judge, source_label="files:test")
    assert report.judge_meta.pairs_judged == 1
    assert report.judge_meta.pairs_failed == 0
    assert report.judge_meta.pairs_unreviewed == 0
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-CON-001")
    assert issue.status == Status.UNVERIFIED
    assert issue.evidence["judge_reason"] == "信息不足"


def test_max_candidates_truncates_and_counts():
    config = KblintConfig(max_candidates=2)
    report = run_check(
        multiple_conflict_docs(5),
        config,
        judge=None,
        source_label="files:test",
    )
    assert report.stats.candidate_pairs_total == 5
    assert report.stats.candidate_pairs_listed == 2
    assert report.stats.candidate_pairs_truncated == 3
    conflict_issues = [issue for issue in report.issues if issue.rule_id == "KB-CON-001"]
    assert len(conflict_issues) == 2
    assert [issue.chunk_ids for issue in conflict_issues] == [
        ["travel-a.md#0", "travel-b.md#0"],
        ["travel-a.md#0", "travel-c.md#0"],
    ]
    assert [issue.id for issue in conflict_issues] == ["KB-CON-001-001", "KB-CON-001-002"]
    assert all(issue.status == Status.UNVERIFIED for issue in conflict_issues)
    # 被 max_candidates 截断的候选不产生 issue，也不计入 unverified 与扣分
    assert report.stats.unverified == 2
    assert report.stats.confirmed == 0
    assert report.unverified_penalty == 2.0
    assert report.score == 98


def test_truncated_candidates_are_not_sent_to_judge():
    judge = FakeJudge()  # 所有复核都返回 None
    report = run_check(
        multiple_conflict_docs(5),
        KblintConfig(max_candidates=2),
        judge,
        source_label="files:test",
    )
    assert report.stats.candidate_pairs_total == 5
    assert report.stats.candidate_pairs_listed == 2
    assert report.stats.candidate_pairs_truncated == 3
    assert len(judge.calls) == 2
    assert report.judge_meta.pairs_judged == 0
    assert report.judge_meta.pairs_failed == 2
    assert report.judge_meta.pairs_unreviewed == 0
    assert len([issue for issue in report.issues if issue.rule_id == "KB-CON-001"]) == 2


def test_judge_max_pairs_leaves_rest_unverified():
    judge = FakeJudge([JudgeResult(verdict="conflict", reason="金额不同")], max_pairs=1)
    report = run_check(
        multiple_conflict_docs(3),
        KblintConfig(),
        judge,
        source_label="files:test",
    )
    assert len(judge.calls) == 1
    assert report.stats.candidate_pairs_total == 3
    assert report.stats.candidate_pairs_listed == 3
    assert report.stats.candidate_pairs_truncated == 0
    assert report.judge_meta.pairs_judged == 1
    assert report.judge_meta.pairs_failed == 0
    assert report.judge_meta.pairs_unreviewed == 2
    conflict_issues = [issue for issue in report.issues if issue.rule_id == "KB-CON-001"]
    assert len(conflict_issues) == 3
    assert [issue.status for issue in conflict_issues] == [
        Status.CONFIRMED,
        Status.UNVERIFIED,
        Status.UNVERIFIED,
    ]
    assert [issue.severity for issue in conflict_issues] == [
        Severity.CRITICAL,
        Severity.MAJOR,
        Severity.MAJOR,
    ]
    assert [issue.id for issue in conflict_issues] == [
        "KB-CON-001-001",
        "KB-CON-001-002",
        "KB-CON-001-003",
    ]
    assert [issue.message for issue in conflict_issues] == [
        "确认矛盾：800 ↔ 1500",
        "疑似矛盾（待复核）：800 ↔ 1500",
        "疑似矛盾（待复核）：800 ↔ 1500",
    ]
    expected_unverified_evidence = {"a": CONFLICT_A_SNIPPET, "b": CONFLICT_B_SNIPPET}
    assert conflict_issues[1].evidence == expected_unverified_evidence
    assert conflict_issues[2].evidence == expected_unverified_evidence
    assert conflict_issues[1].action == "review"
    assert report.stats.confirmed == 1
    assert report.stats.unverified == 2
    assert report.unverified_penalty == 2.0


def test_paraphrase_candidates_only_with_judge():
    docs = paraphrase_pair_docs()
    without_judge = run_check(docs, KblintConfig(), judge=None, source_label="files:test")
    assert without_judge.issues == []
    assert all(issue.rule_id != "KB-DUP-004" for issue in without_judge.issues)
    assert without_judge.stats.candidate_pairs_total == 0
    assert without_judge.stats.candidate_pairs_listed == 0
    assert without_judge.stats.candidate_pairs_truncated == 0

    judge = FakeJudge(
        [
            JudgeResult(
                verdict="conflict",
                reason="同一信息的换种说法",
                suggestion="保留一条，删除冗余条目",
            )
        ]
    )
    report = run_check(docs, KblintConfig(), judge, source_label="files:test")
    dup_issues = [issue for issue in report.issues if issue.rule_id == "KB-DUP-004"]
    assert len(dup_issues) == 1
    issue = dup_issues[0]
    assert issue.status == Status.CONFIRMED
    assert issue.severity == Severity.MAJOR
    assert issue.category == "duplicate"
    assert issue.action == "delete"
    assert issue.message.startswith("同义重复（判官确认）：")
    assert issue.suggestion == "保留一条，删除冗余条目"
    assert issue.chunk_ids == ["handbook-a.md#0", "handbook-b.md#0"]
    assert issue.document_id == "handbook-a.md"
    assert issue.document_title == "handbook-a"
    assert issue.evidence == {
        "a": PARAPHRASE_TEXTS["a"],
        "b": PARAPHRASE_TEXTS["b"],
        "similarity": 0.689,
        "judge_reason": "同一信息的换种说法",
    }
    assert issue.id == "KB-DUP-004-001"
    assert judge.calls == [("paraphrase", PARAPHRASE_TEXTS["a"], PARAPHRASE_TEXTS["b"])]
    assert report.judge_meta.pairs_judged == 1
    assert report.stats.confirmed == 1
    assert report.stats.unverified == 0
    assert report.stats.candidate_pairs_total == 1


def test_unreviewed_paraphrase_candidate_is_unverified_dup_004():
    judge = FakeJudge(max_pairs=0)
    report = run_check(paraphrase_pair_docs(), KblintConfig(), judge, source_label="files:test")
    dup_issues = [issue for issue in report.issues if issue.rule_id == "KB-DUP-004"]
    assert len(dup_issues) == 1
    issue = dup_issues[0]
    assert issue.id == "KB-DUP-004-001"
    assert issue.status == Status.UNVERIFIED
    assert issue.severity == Severity.MAJOR
    assert issue.category == "duplicate"
    assert issue.action == "review"
    assert issue.message.startswith("疑似同义重复（待复核）：")
    assert issue.suggestion == ""
    assert issue.chunk_ids == ["handbook-a.md#0", "handbook-b.md#0"]
    assert issue.evidence == {
        "a": PARAPHRASE_TEXTS["a"],
        "b": PARAPHRASE_TEXTS["b"],
        "similarity": 0.689,
    }
    assert judge.calls == []
    assert report.judge_meta.enabled is True
    assert report.judge_meta.pairs_judged == 0
    assert report.judge_meta.pairs_failed == 0
    assert report.judge_meta.pairs_unreviewed == 1
    assert report.stats.unverified == 1


def test_dismissed_paraphrase_does_not_consume_issue_id():
    judge = FakeJudge([JudgeResult(verdict="consistent")], max_pairs=1)
    report = run_check(paraphrase_docs(), KblintConfig(), judge, source_label="files:test")
    assert len(judge.calls) == 1
    assert report.judge_meta.pairs_judged == 1
    assert report.judge_meta.pairs_unreviewed == 1
    dup_issues = [issue for issue in report.issues if issue.rule_id == "KB-DUP-004"]
    assert len(dup_issues) == 1
    assert dup_issues[0].id == "KB-DUP-004-001"
    assert dup_issues[0].status == Status.UNVERIFIED
    assert dup_issues[0].chunk_ids == ["handbook-c.md#0", "handbook-d.md#0"]


def test_pipeline_issue_ids_unique_and_sequential_per_rule():
    docs = [
        conflict_doc("travel-a.md", "800", FILLERS[0]),
        conflict_doc("travel-b.md", "1500", FILLERS[1]),
        conflict_doc("travel-c.md", "1500", FILLERS[2]),
        *paraphrase_docs(),
    ]
    judge = FakeJudge(
        [
            JudgeResult(verdict="conflict", reason="金额不一致"),
            JudgeResult(verdict="conflict", reason="金额不一致"),
            JudgeResult(verdict="conflict", reason="同义重复"),
            JudgeResult(verdict="conflict", reason="同义重复"),
        ]
    )
    report = run_check(docs, KblintConfig(), judge, source_label="files:test")
    pipeline_issues = [
        issue for issue in report.issues if issue.rule_id in {"KB-CON-001", "KB-DUP-004"}
    ]
    assert [issue.id for issue in pipeline_issues] == [
        "KB-CON-001-001",
        "KB-CON-001-002",
        "KB-DUP-004-001",
        "KB-DUP-004-002",
    ]
    assert len({issue.id for issue in report.issues}) == len(report.issues)
    assert all(issue.id for issue in report.issues)
    assert [call[0] for call in judge.calls] == [
        "conflict",
        "conflict",
        "paraphrase",
        "paraphrase",
    ]


def test_check_ready_error_propagates():
    judge = FakeJudge(ready_error=JudgeUnavailableError("Ollama 未启动"))
    with pytest.raises(JudgeUnavailableError, match="Ollama 未启动"):
        run_check(conflict_docs(), KblintConfig(), judge, source_label="files:test")
    assert judge.ready_calls == 1
    assert judge.calls == []


def test_all_judges_failed_condition():
    judge = FakeJudge()  # 没有预设结果，review() 一律返回 None
    report = run_check(conflict_docs(), KblintConfig(), judge, source_label="files:test")
    assert report.judge_meta.enabled is True
    assert report.judge_meta.pairs_judged == 0
    assert report.judge_meta.pairs_failed == 1
    assert report.judge_meta.pairs_unreviewed == 0
    assert (
        report.judge_meta.enabled
        and report.judge_meta.pairs_judged == 0
        and report.judge_meta.pairs_failed > 0
    )
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-CON-001")
    assert issue.status == Status.UNVERIFIED


def stats_docs():
    docs = conflict_docs()
    docs.append(
        make_doc(
            "archive.md",
            ["本文件为历史版本说明，仅用于归档留存，请勿在业务办理过程中继续引用。"],
            available_fields=[],
            date="2020-01-01",
        )
    )
    return docs


def test_stats_counts_report_fields_and_score_consistency():
    config = KblintConfig()
    report = run_check(
        stats_docs(),
        config,
        judge=None,
        source_label="files:stats",
        now=date(2026, 12, 22),
    )
    assert [issue.rule_id for issue in report.issues] == ["KB-STA-001", "KB-CON-001"]
    assert [issue.id for issue in report.issues] == ["KB-STA-001-001", "KB-CON-001-001"]
    assert report.stats.documents == 3
    assert report.stats.chunks == 3
    assert report.stats.confirmed == 1
    assert report.stats.unverified == 1
    assert report.stats.counts_by_severity == {"critical": 0, "major": 2, "minor": 0}
    assert report.stats.counts_by_category == {
        category: (1 if category in {"stale", "conflict"} else 0)
        for category in CATEGORIES
    }
    assert report.stats.candidate_pairs_total == 1
    assert report.stats.candidate_pairs_listed == 1
    assert report.stats.candidate_pairs_truncated == 0

    expected = score_issues(report.issues, chunks=report.stats.chunks, options=config.rules)
    assert report.score == expected.score
    assert report.confirmed_penalty == expected.confirmed_penalty
    assert report.unverified_penalty == expected.unverified_penalty
    assert report.category_scores == expected.category_scores
    assert report.score == 72
    assert report.category_scores["stale"] == 73
    assert report.category_scores["conflict"] == 100
    assert list(report.category_scores) == CATEGORIES

    assert report.tool_version == kblint.__version__ == "0.2.0"
    assert report.schema_version == "1"
    assert report.source_label == "files:stats"
    assert report.created_at.endswith("+00:00")
    assert datetime.fromisoformat(report.created_at).utcoffset().total_seconds() == 0
    assert datetime.fromisoformat(report.created_at).isoformat(timespec="seconds") == (
        report.created_at
    )


def test_judge_reason_presence_rules():
    confirmed_judge = FakeJudge([JudgeResult(verdict="conflict", reason="")])
    report = run_check(conflict_docs(), KblintConfig(), confirmed_judge, source_label="test")
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-CON-001")
    assert issue.evidence["judge_reason"] == ""

    unclear_judge = FakeJudge([JudgeResult(verdict="unclear", reason="")])
    report = run_check(conflict_docs(), KblintConfig(), unclear_judge, source_label="test")
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-CON-001")
    assert "judge_reason" not in issue.evidence

    unclear_paraphrase_judge = FakeJudge([JudgeResult(verdict="unclear", reason="")])
    report = run_check(
        paraphrase_pair_docs(),
        KblintConfig(),
        unclear_paraphrase_judge,
        source_label="test",
    )
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-DUP-004")
    assert issue.status == Status.UNVERIFIED
    assert issue.evidence == {
        "a": PARAPHRASE_TEXTS["a"],
        "b": PARAPHRASE_TEXTS["b"],
        "similarity": 0.689,
    }

    reason_paraphrase_judge = FakeJudge(
        [JudgeResult(verdict="unclear", reason="语义相近但不确定")]
    )
    report = run_check(
        paraphrase_pair_docs(),
        KblintConfig(),
        reason_paraphrase_judge,
        source_label="test",
    )
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-DUP-004")
    assert issue.evidence["judge_reason"] == "语义相近但不确定"


def test_document_info_filled_from_chunk():
    docs = conflict_docs()
    docs[0].chunks[0].title = ""
    docs[0].title = "差旅报销制度甲"
    docs[1].title = "差旅报销制度乙"
    report = run_check(docs, KblintConfig(), judge=None, source_label="test")
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-CON-001")
    assert issue.document_id == "travel-a.md"
    assert issue.document_title == "差旅报销制度甲"
    assert issue.chunk_ids == ["travel-a.md#0", "travel-b.md#0"]

    docs = conflict_docs()
    docs[0].title = "文档级标题"
    docs[0].chunks[0].title = "块级标题"
    report = run_check(docs, KblintConfig(), judge=None, source_label="test")
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-CON-001")
    assert issue.document_id == "travel-a.md"
    assert issue.document_title == "块级标题"

    docs = conflict_docs()
    docs[0].chunks[0].title = None
    docs[0].title = None
    report = run_check(docs, KblintConfig(), judge=None, source_label="test")
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-CON-001")
    assert issue.document_id == "travel-a.md"
    assert issue.document_title is None


def test_progress_callback_receives_messages():
    messages: list[str] = []
    judge = FakeJudge([JudgeResult(verdict="conflict", reason="不一致")])
    run_check(
        conflict_docs(),
        KblintConfig(),
        judge,
        source_label="test",
        progress=messages.append,
    )
    assert messages == ["确定性规则检查", "候选抽取", "判官复核 1/1", "计分组装"]

    no_judge_messages: list[str] = []
    run_check(
        conflict_docs(),
        KblintConfig(),
        judge=None,
        source_label="test",
        progress=no_judge_messages.append,
    )
    assert no_judge_messages == ["确定性规则检查", "候选抽取", "计分组装"]

    report = run_check(conflict_docs(), KblintConfig(), judge=None, source_label="test")
    assert report.score == 99


def test_cache_hits_taken_from_judge():
    judge = FakeJudge([JudgeResult(verdict="consistent")], cache_hits=3)
    report = run_check(conflict_docs(), KblintConfig(), judge, source_label="test")
    assert report.judge_meta.cache_hits == 3

    class NoCacheJudge:
        model = "no-cache"
        prompt_version = "v1"
        max_pairs = 10

        def check_ready(self) -> None:
            return None

        def review(self, kind: str, a_text: str, b_text: str) -> JudgeResult:
            return JudgeResult(verdict="consistent")

    report = run_check(conflict_docs(), KblintConfig(), NoCacheJudge(), source_label="test")
    assert report.judge_meta.cache_hits == 0
    assert report.judge_meta.model == "no-cache"
    assert report.judge_meta.prompt_version == "v1"
    assert report.judge_meta.pairs_judged == 1


def test_judge_duration_is_rounded_to_three_decimals(monkeypatch):
    ticks = iter([10.0, 10.12345])

    def fake_monotonic() -> float:
        return next(ticks, 10.12345)

    monkeypatch.setattr("kblint.pipeline.time.monotonic", fake_monotonic)
    judge = FakeJudge([JudgeResult(verdict="conflict", reason="不一致")])
    report = run_check(conflict_docs(), KblintConfig(), judge, source_label="test")
    assert report.judge_meta.duration_s == 0.123


def test_stale_issue_gets_judge_suggestion_without_changing_status_or_counts():
    judge = FakeJudge(
        by_kind={
            "stale": [
                JudgeResult(
                    verdict="conflict",
                    reason="新版已取代旧版",
                    suggestion="删除旧版本或标记为已废止",
                )
            ]
        }
    )
    report = run_check(
        stale_docs(),
        KblintConfig(),
        judge,
        source_label="files:test",
        now=STALE_NOW,
    )
    stale_issues = [issue for issue in report.issues if issue.rule_id == "KB-STA-002"]
    assert len(stale_issues) == 1
    issue = stale_issues[0]
    assert issue.suggestion == (
        STALE_ORIGINAL_SUGGESTION + "；判官建议：删除旧版本或标记为已废止"
    )
    assert issue.status == Status.CONFIRMED
    assert issue.severity == Severity.MAJOR
    assert issue.document_id == "travel-policy-2024.md"
    assert issue.document_title == "差旅报销制度（2024）"
    assert issue.evidence == {"family": "差旅报销制度", "newest": "travel-policy-2025.md"}
    assert judge.calls == [("stale", STALE_OLD_TEXTS[1], STALE_NEW_TEXTS[0])]
    assert report.judge_meta.pairs_judged == 0
    assert report.judge_meta.pairs_failed == 0
    assert report.judge_meta.pairs_unreviewed == 0
    assert report.judge_meta.stale_judged == 1
    assert report.judge_meta.stale_failed == 0
    assert report.stats.candidate_pairs_total == 0
    assert report.stats.confirmed == 1
    assert report.stats.unverified == 0


@pytest.mark.parametrize(
    "result",
    [
        None,
        JudgeResult(verdict="consistent"),
        JudgeResult(verdict="unclear", suggestion="不应写入"),
        JudgeResult(verdict="conflict", suggestion=""),
    ],
    ids=["none", "consistent", "unclear", "empty-suggestion"],
)
def test_stale_issue_unchanged_when_judge_does_not_confirm(result):
    judge = FakeJudge(by_kind={"stale": [result]})
    report = run_check(
        stale_docs(),
        KblintConfig(),
        judge,
        source_label="files:test",
        now=STALE_NOW,
    )
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-STA-002")
    assert issue.suggestion == STALE_ORIGINAL_SUGGESTION
    assert issue.status == Status.CONFIRMED
    assert issue.severity == Severity.MAJOR
    assert issue.evidence == {"family": "差旅报销制度", "newest": "travel-policy-2025.md"}
    assert len(judge.calls) == 1
    assert judge.calls[0][0] == "stale"
    assert report.judge_meta.stale_judged == (0 if result is None else 1)
    assert report.judge_meta.stale_failed == (1 if result is None else 0)


def test_stale_review_without_judge_keeps_original_suggestion():
    report = run_check(
        stale_docs(),
        KblintConfig(),
        judge=None,
        source_label="files:test",
        now=STALE_NOW,
    )
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-STA-002")
    assert issue.suggestion == STALE_ORIGINAL_SUGGESTION
    assert report.judge_meta.enabled is False
    assert report.judge_meta.stale_judged == 0
    assert report.judge_meta.stale_failed == 0


def test_stale_review_tie_prefers_earlier_chunk():
    old_text_a = "旧版本说明文字用于验证并列相似度时优先选择靠前的文本块，内容不含数字。"
    old_text_b = old_text_a + "   "
    new_text = "新版本通知内容与旧版本差异很大，仅保留少量共同词语以便计算相似程度。"
    docs = [
        make_doc(
            "travel-policy-2024.md",
            [old_text_a, old_text_b],
            title="差旅报销制度（2024）",
            available_fields=[],
            date="2025-01-01",
        ),
        make_doc(
            "travel-policy-2025.md",
            [new_text],
            title="差旅报销制度（2025）",
            available_fields=[],
            date="2025-06-01",
        ),
    ]
    judge = FakeJudge(by_kind={"stale": [JudgeResult(verdict="conflict", suggestion="删除旧版")]})
    run_check(docs, KblintConfig(), judge, source_label="test", now=STALE_NOW)
    stale_calls = [call for call in judge.calls if call[0] == "stale"]
    assert stale_calls == [("stale", old_text_a, new_text)]


def test_block_level_issues_get_text_snippet_and_sensitive_never_does():
    dup_text = "这是一段重复的文本块内容，用于验证原文片段证据会被附加上去。"
    id_text = "身份证号：11010519491231002X"
    docs = [
        make_doc("a.md", [dup_text, id_text], available_fields=[]),
        make_doc("b.md", [dup_text], available_fields=[]),
    ]
    report = run_check(docs, KblintConfig(), judge=None, source_label="files:test")

    dup = next(issue for issue in report.issues if issue.rule_id == "KB-DUP-001")
    assert dup.evidence["count"] == 2
    assert dup.evidence["text"] == dup_text

    sensitive = [issue for issue in report.issues if issue.category == "sensitive"]
    assert sensitive
    for issue in sensitive:
        assert "text" not in issue.evidence

    for issue in report.issues:
        if "a" in issue.evidence or "b" in issue.evidence:
            assert "text" not in issue.evidence


def test_non_sensitive_issues_and_judge_prompts_redact_raw_pii():
    raw_id = "11010519491231002X"
    raw_phone = "13812345678"
    raw_email = "zhangsan@example.com"
    raw_card = "6222020200112233446"
    dup_text = (
        f"重复文本块包含身份证 {raw_id}、手机 {raw_phone}、邮箱 {raw_email} "
        f"与银行卡 {raw_card}，用于验证跨规则脱敏。"
    )
    docs = [
        make_doc("a.md", [dup_text], available_fields=[]),
        make_doc("b.md", [dup_text], available_fields=[]),
        make_doc(
            "c.md",
            [f"住宿上限 800 元，联系人 {raw_phone}。"],
            available_fields=[],
        ),
        make_doc(
            "d.md",
            [f"住宿上限 1500 元，联系人 {raw_phone}。"],
            available_fields=[],
        ),
    ]
    judge = FakeJudge(
        default_result=JudgeResult(
            verdict="unclear",
            reason=f"原文包含 {raw_phone} 需要人工确认",
            suggestion=f"脱敏后再联系 {raw_email}",
        )
    )
    report = run_check(docs, KblintConfig(), judge, source_label="files:test")

    serialized = report.model_dump_json()
    for raw in (raw_id, raw_phone, raw_email, raw_card):
        assert raw not in serialized, raw
    assert "110***********002X" in serialized
    assert "138****5678" in serialized
    assert "z***@example.com" in serialized
    assert "622************3446" in serialized
    assert judge.calls
    for _, a_text, b_text in judge.calls:
        for raw in (raw_id, raw_phone, raw_email, raw_card):
            assert raw not in a_text and raw not in b_text


def test_block_level_snippet_truncates_long_chunk_text():
    long_text = "重复的长文本内容。" * 20
    assert len(long_text) > 160
    docs = [
        make_doc("a.md", [long_text], available_fields=[]),
        make_doc("b.md", [long_text], available_fields=[]),
    ]
    report = run_check(docs, KblintConfig(), judge=None, source_label="files:test")
    dup = next(issue for issue in report.issues if issue.rule_id == "KB-DUP-001")
    assert dup.evidence["text"] == long_text[:160] + "…"
    assert len(dup.evidence["text"]) == 161


def test_document_level_issues_do_not_get_chunk_text_snippet():
    docs = [make_doc("d.md", ["正文内容足够长但不构成重复或噪声问题。"], available_fields=["url"])]
    report = run_check(docs, KblintConfig(), judge=None, source_label="files:test")
    metadata_issue = next(
        issue for issue in report.issues if issue.rule_id == "KB-MET-001"
    )
    assert metadata_issue.chunk_ids == []
    assert metadata_issue.evidence == {"missing": ["url"]}
    assert "text" not in metadata_issue.evidence


@pytest.mark.parametrize("old_texts", [[], ["   "]], ids=["no-chunks", "no-shingles"])
def test_stale_review_skipped_without_usable_chunks(old_texts):
    docs = [
        make_doc(
            "travel-policy-2024.md",
            list(old_texts),
            title="差旅报销制度（2024）",
            available_fields=[],
            date="2025-01-01",
        ),
        make_doc(
            "travel-policy-2025.md",
            [STALE_NEW_TEXTS[0]],
            title="差旅报销制度（2025）",
            available_fields=[],
            date="2025-06-01",
        ),
    ]
    judge = FakeJudge(by_kind={"stale": [JudgeResult(verdict="conflict", suggestion="不应写入")]})
    report = run_check(
        docs,
        KblintConfig(),
        judge,
        source_label="test",
        now=STALE_NOW,
    )
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-STA-002")
    assert issue.suggestion == STALE_ORIGINAL_SUGGESTION
    assert judge.calls == []
    assert report.judge_meta.stale_judged == 0
    assert report.judge_meta.stale_failed == 0


def test_stale_review_redacts_pii_in_inputs_and_result():
    raw_phone = "13812345678"
    raw_email = "zhangsan@example.com"
    old_texts = tuple(f"{text} 联系人 {raw_phone}" for text in STALE_OLD_TEXTS)
    new_texts = tuple(f"{text} 反馈邮箱 {raw_email}" for text in STALE_NEW_TEXTS)
    judge = FakeJudge(
        by_kind={
            "stale": [
                JudgeResult(
                    verdict="conflict",
                    reason=f"旧版联系人 {raw_phone} 已失效",
                    suggestion=f"先联系 {raw_email} 再删除旧版",
                )
            ]
        }
    )
    report = run_check(
        stale_docs(old_texts, new_texts),
        KblintConfig(),
        judge,
        source_label="files:test",
        now=STALE_NOW,
    )
    assert len(judge.calls) == 1
    _, old_text, new_text = judge.calls[0]
    assert raw_phone not in old_text and "138****5678" in old_text
    assert raw_email not in new_text and "z***@example.com" in new_text
    serialized = report.model_dump_json()
    assert raw_phone not in serialized
    assert raw_email not in serialized
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-STA-002")
    assert "z***@example.com" in issue.suggestion


def test_stale_review_respects_shared_max_pairs_budget():
    judge = FakeJudge(
        by_kind={"stale": [JudgeResult(verdict="conflict", suggestion="删除旧版")]},
        max_pairs=0,
    )
    report = run_check(
        stale_docs(),
        KblintConfig(),
        judge,
        source_label="files:test",
        now=STALE_NOW,
    )
    assert judge.calls == []
    assert report.judge_meta.stale_judged == 0
    assert report.judge_meta.stale_failed == 0
    issue = next(issue for issue in report.issues if issue.rule_id == "KB-STA-002")
    assert issue.suggestion == STALE_ORIGINAL_SUGGESTION


def test_sanitize_redacts_document_title_id_and_chunk_ids():
    raw_phone = "13812345678"
    docs = [
        make_doc(
            f"contact-{raw_phone}.md",
            [f"联系人电话 {raw_phone}，用于测试标题与标识脱敏。"],
            title=f"联系人 {raw_phone}",
            available_fields=[],
        )
    ]
    report = run_check(docs, KblintConfig(), judge=None, source_label="files:test")
    assert report.issues
    serialized = report.model_dump_json()
    assert raw_phone not in serialized
    assert "138****5678" in serialized
    for issue in report.issues:
        assert raw_phone not in (issue.document_title or "")
        assert raw_phone not in (issue.document_id or "")
        assert all(raw_phone not in chunk_id for chunk_id in issue.chunk_ids)
