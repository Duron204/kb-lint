"""流水线：确定性规则 → 候选抽取 → 判官复核 → 计分 → 组装 Report。

流程与约束（见设计规格 §7.2、§7.4、§7.8）：

1. 确定性规则全部产出 ``confirmed`` issue（编号由规则执行器统一分配）；
2. 抽取矛盾候选；仅当启用判官时抽取同义重复候选；合并时冲突在前、各自按
   ``similarity`` 降序稳定排序，按 ``config.max_candidates`` 截断（被截断的候选
   只计入 ``stats.candidate_pairs_*``，不产生 issue）；
3. 无判官：列出的矛盾候选全部记为 ``unverified``（KB-CON-001，动作 ``review``）；
4. 有判官：先 ``judge.check_ready()``（不可用时异常直接向上抛）；前
   ``min(len(listed), judge.max_pairs)`` 个候选送 ``judge.review``：
   - ``conflict`` → 已确认 issue（冲突类按金额/日期定 CRITICAL/MAJOR；
     同义重复为 KB-DUP-004，动作 ``delete``）；
   - ``consistent`` → 驳回，不进入报告；
   - ``unclear`` 或 ``review()`` 返回 ``None`` → ``unverified``；
   - 超出 ``judge.max_pairs`` 的候选 → ``unverified`` 并计入 ``pairs_unreviewed``；
5. 对确定性 ``KB-STA-002``（多版本并存）用判官复核最相似块对，确认时补充建议，
   不改状态/严重度/证据；发送前同样脱敏，且与候选复核共享 ``judge.max_pairs``
   预算，调用数单列在 ``judge_meta.stale_judged`` / ``stale_failed``；
6. 计分（:func:`kblint.scoring.score_issues`）并组装 :class:`Report`。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, date, datetime

import kblint
from kblint.config import KblintConfig
from kblint.judge.base import Judge
from kblint.models import (
    CATEGORIES,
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
from kblint.rules import run_deterministic_rules
from kblint.rules.conflict import find_conflict_candidates, find_paraphrase_candidates
from kblint.rules.sensitive import redact_sensitive
from kblint.scoring import score_issues
from kblint.textutil import jaccard, shingles

CONFLICT_RULE_ID = "KB-CON-001"
PARAPHRASE_RULE_ID = "KB-DUP-004"
STALE_VERSION_RULE_ID = "KB-STA-002"
PARAPHRASE_SUMMARY_CHARS = 30
STALE_SUGGESTION_SEPARATOR = "；判官建议："
BLOCK_SNIPPET_MAX_CHARS = 160


def _emit(progress: Callable[[str], None] | None, message: str) -> None:
    """向可选的进度回调发送一条中文步骤消息。"""
    if progress is not None:
        progress(message)


def _index_chunks(documents: list[Document]) -> tuple[list[Chunk], dict[str, Chunk]]:
    """按文档、块顺序展平所有块，并建立 chunk id → Chunk 的索引。"""
    chunks = [chunk for document in documents for chunk in document.chunks]
    return chunks, {chunk.id: chunk for chunk in chunks}


def _next_issue_id(counters: dict[str, int], rule_id: str) -> str:
    """按规则分配流水线生成 issue 的连续编号：``<rule_id>-<序号:03d>``。"""
    number = counters.get(rule_id, 0) + 1
    counters[rule_id] = number
    return f"{rule_id}-{number:03d}"


def _rule_id_for(candidate: Candidate) -> str:
    """候选类型对应的规则编号。"""
    return PARAPHRASE_RULE_ID if candidate.kind == "paraphrase" else CONFLICT_RULE_ID


def _document_info(
    candidate: Candidate,
    chunks_by_id: dict[str, Chunk],
    documents_by_id: dict[str, Document],
) -> tuple[str | None, str | None]:
    """由候选的 a 块反查所属文档 id 与标题（块标题为空时回退到文档标题）。"""
    chunk = chunks_by_id.get(candidate.a_chunk_id)
    if chunk is None:
        return None, None
    title = chunk.title if chunk.title else None
    if title is None:
        document = documents_by_id.get(chunk.document_id)
        title = document.title if document is not None else None
    return chunk.document_id, title


def _clip_snippet(text: str, limit: int = PARAPHRASE_SUMMARY_CHARS) -> str:
    """折叠空白并截取摘要，超出上限时加省略号。"""
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[:limit] + "…"


def _paraphrase_summary(candidate: Candidate) -> str:
    """把一对同义重复片段摘要成一行消息片段。"""
    return (
        f"「{_clip_snippet(candidate.a_snippet)}」"
        f"≈「{_clip_snippet(candidate.b_snippet)}」"
    )


def _build_conflict_issue(
    candidate: Candidate,
    chunks_by_id: dict[str, Chunk],
    documents_by_id: dict[str, Document],
    issue_id: str,
    *,
    confirmed: bool,
    reason: str | None = None,
    suggestion: str = "",
) -> Issue:
    """构造矛盾类 issue（KB-CON-001）。

    已确认时严重度按 ``involves_amount_or_date`` 取 CRITICAL 或 MAJOR，证据含
    两侧数值与 ``judge_reason``；未确认时固定 MAJOR/``unverified``，仅在判官
    给出非空理由时附 ``judge_reason``。
    """
    document_id, document_title = _document_info(candidate, chunks_by_id, documents_by_id)
    evidence: dict = {"a": candidate.a_snippet, "b": candidate.b_snippet}
    if confirmed:
        severity = Severity.CRITICAL if candidate.involves_amount_or_date else Severity.MAJOR
        status = Status.CONFIRMED
        message = f"确认矛盾：{candidate.a_value} ↔ {candidate.b_value}"
        evidence["a_value"] = candidate.a_value
        evidence["b_value"] = candidate.b_value
        evidence["judge_reason"] = reason or ""
    else:
        severity = Severity.MAJOR
        status = Status.UNVERIFIED
        message = f"疑似矛盾（待复核）：{candidate.a_value} ↔ {candidate.b_value}"
        if reason:
            evidence["judge_reason"] = reason
    return Issue(
        id=issue_id,
        rule_id=CONFLICT_RULE_ID,
        category="conflict",
        severity=severity,
        status=status,
        message=message,
        suggestion=suggestion,
        action="review",
        chunk_ids=[candidate.a_chunk_id, candidate.b_chunk_id],
        document_id=document_id,
        document_title=document_title,
        evidence=evidence,
    )


def _build_paraphrase_issue(
    candidate: Candidate,
    chunks_by_id: dict[str, Chunk],
    documents_by_id: dict[str, Document],
    issue_id: str,
    *,
    confirmed: bool,
    reason: str | None = None,
    suggestion: str = "",
) -> Issue:
    """构造同义重复 issue（KB-DUP-004）：确认时动作为 ``delete``，否则待复核。"""
    document_id, document_title = _document_info(candidate, chunks_by_id, documents_by_id)
    evidence: dict = {
        "a": candidate.a_snippet,
        "b": candidate.b_snippet,
        "similarity": candidate.similarity,
    }
    summary = _paraphrase_summary(candidate)
    if confirmed:
        status = Status.CONFIRMED
        action = "delete"
        message = f"同义重复（判官确认）：{summary}"
        evidence["judge_reason"] = reason or ""
    else:
        status = Status.UNVERIFIED
        action = "review"
        message = f"疑似同义重复（待复核）：{summary}"
        if reason:
            evidence["judge_reason"] = reason
    return Issue(
        id=issue_id,
        rule_id=PARAPHRASE_RULE_ID,
        category="duplicate",
        severity=Severity.MAJOR,
        status=status,
        message=message,
        suggestion=suggestion,
        action=action,
        chunk_ids=[candidate.a_chunk_id, candidate.b_chunk_id],
        document_id=document_id,
        document_title=document_title,
        evidence=evidence,
    )


def _unverified_issue(
    candidate: Candidate,
    chunks_by_id: dict[str, Chunk],
    documents_by_id: dict[str, Document],
    counters: dict[str, int],
    *,
    reason: str | None = None,
) -> Issue:
    """为候选构造待复核 issue，并按规则分配编号。"""
    issue_id = _next_issue_id(counters, _rule_id_for(candidate))
    if candidate.kind == "paraphrase":
        return _build_paraphrase_issue(
            candidate,
            chunks_by_id,
            documents_by_id,
            issue_id,
            confirmed=False,
            reason=reason,
        )
    return _build_conflict_issue(
        candidate,
        chunks_by_id,
        documents_by_id,
        issue_id,
        confirmed=False,
        reason=reason,
    )


def _issues_without_judge(
    listed: list[Candidate],
    chunks_by_id: dict[str, Chunk],
    documents_by_id: dict[str, Document],
    counters: dict[str, int],
) -> list[Issue]:
    """无判官模式：列出的候选全部转为待复核 issue（此模式下不会抽取 paraphrase）。"""
    return [
        _unverified_issue(candidate, chunks_by_id, documents_by_id, counters)
        for candidate in listed
    ]


def _review_candidates(
    listed: list[Candidate],
    judge: Judge,
    chunks_by_id: dict[str, Chunk],
    documents_by_id: dict[str, Document],
    counters: dict[str, int],
    progress: Callable[[str], None] | None,
) -> tuple[list[Issue], int, int, int]:
    """按 ``judge.max_pairs`` 复核已列出候选。

    返回 ``(issues, pairs_judged, pairs_failed, pairs_unreviewed)``：
    ``pairs_judged`` 计入所有拿到 ``JudgeResult`` 的候选（含 unclear），
    ``pairs_failed`` 计入 ``review()`` 返回 ``None`` 的候选，
    ``pairs_unreviewed`` 计入超出上限未送判官的候选。
    """
    limit = max(0, min(len(listed), judge.max_pairs))
    issues: list[Issue] = []
    pairs_judged = 0
    pairs_failed = 0
    pairs_unreviewed = 0
    for index, candidate in enumerate(listed):
        if index >= limit:
            pairs_unreviewed += 1
            issues.append(_unverified_issue(candidate, chunks_by_id, documents_by_id, counters))
            continue
        _emit(progress, f"判官复核 {index + 1}/{limit}")
        result = judge.review(candidate.kind, candidate.a_snippet, candidate.b_snippet)
        if result is None:
            pairs_failed += 1
            issues.append(_unverified_issue(candidate, chunks_by_id, documents_by_id, counters))
            continue
        pairs_judged += 1
        if result.verdict == "consistent":
            continue
        if result.verdict != "conflict":
            issues.append(
                _unverified_issue(
                    candidate,
                    chunks_by_id,
                    documents_by_id,
                    counters,
                    reason=result.reason,
                )
            )
            continue
        issue_id = _next_issue_id(counters, _rule_id_for(candidate))
        if candidate.kind == "paraphrase":
            issues.append(
                _build_paraphrase_issue(
                    candidate,
                    chunks_by_id,
                    documents_by_id,
                    issue_id,
                    confirmed=True,
                    reason=result.reason,
                    suggestion=result.suggestion,
                )
            )
        else:
            issues.append(
                _build_conflict_issue(
                    candidate,
                    chunks_by_id,
                    documents_by_id,
                    issue_id,
                    confirmed=True,
                    reason=result.reason,
                    suggestion=result.suggestion,
                )
            )
    return issues, pairs_judged, pairs_failed, pairs_unreviewed


def _most_similar_chunk_pair(
    old_doc: Document,
    new_doc: Document,
) -> tuple[Chunk, Chunk] | None:
    """取旧/新文档间 Jaccard 相似度最高的一对块；并列时保留块顺序靠前者。

    忽略 shingle 集合为空的块；任一侧没有可用块时返回 ``None``。
    """
    old_items = [(chunk, shingles(chunk.text)) for chunk in old_doc.chunks]
    old_items = [(chunk, tokens) for chunk, tokens in old_items if tokens]
    new_items = [(chunk, shingles(chunk.text)) for chunk in new_doc.chunks]
    new_items = [(chunk, tokens) for chunk, tokens in new_items if tokens]
    if not old_items or not new_items:
        return None
    best_pair: tuple[Chunk, Chunk] | None = None
    best_score = -1.0
    for old_chunk, old_tokens in old_items:
        for new_chunk, new_tokens in new_items:
            score = jaccard(old_tokens, new_tokens)
            if score > best_score:
                best_score = score
                best_pair = (old_chunk, new_chunk)
    return best_pair


def _apply_stale_suggestions(
    issues: list[Issue],
    documents_by_id: dict[str, Document],
    judge: Judge,
    progress: Callable[[str], None] | None,
    *,
    max_calls: int,
) -> tuple[int, int]:
    """对确定性 KB-STA-002 issue 用判官补充旧版本建议。

    仅当判官判定 ``conflict`` 且给出非空 ``suggestion`` 时追加到原建议之后，
    不改变该 issue 的状态、严重度与证据。发送给判官的文本先脱敏，且最多调用
    ``max_calls`` 次（与候选复核共享 ``judge.max_pairs`` 预算）。返回
    ``(stale_judged, stale_failed)``。
    """
    stale_issues = [issue for issue in issues if issue.rule_id == STALE_VERSION_RULE_ID]
    if not stale_issues or max_calls <= 0:
        return 0, 0
    _emit(progress, "旧版本建议复核")
    stale_judged = 0
    stale_failed = 0
    for issue in stale_issues:
        if stale_judged + stale_failed >= max_calls:
            break
        old_doc = documents_by_id.get(issue.document_id) if issue.document_id else None
        newest_id = issue.evidence.get("newest")
        new_doc = documents_by_id.get(newest_id) if isinstance(newest_id, str) else None
        if old_doc is None or new_doc is None:
            continue
        pair = _most_similar_chunk_pair(old_doc, new_doc)
        if pair is None:
            continue
        old_chunk, new_chunk = pair
        result = judge.review(
            "stale",
            redact_sensitive(old_chunk.text),
            redact_sensitive(new_chunk.text),
        )
        if result is None:
            stale_failed += 1
            continue
        stale_judged += 1
        if result.verdict != "conflict" or not result.suggestion:
            continue
        if issue.suggestion:
            issue.suggestion = (
                f"{issue.suggestion}{STALE_SUGGESTION_SEPARATOR}{result.suggestion}"
            )
        else:
            issue.suggestion = result.suggestion
    return stale_judged, stale_failed


def _redact_candidates(candidates: list[Candidate]) -> list[Candidate]:
    """候选片段可能来自任意文档，先把其中的敏感值脱敏再交给判官与报告。"""
    return [
        candidate.model_copy(
            update={
                "a_snippet": redact_sensitive(candidate.a_snippet),
                "b_snippet": redact_sensitive(candidate.b_snippet),
            }
        )
        for candidate in candidates
    ]


def _redact_value(value: object) -> object:
    if isinstance(value, str):
        return redact_sensitive(value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact_value(item) for key, item in value.items()}
    return value


def _sanitize_issues(issues: list[Issue]) -> None:
    """兜底脱敏：任何 issue 的文本字段、定位字段与证据都不允许出现未脱敏的敏感值。"""
    for issue in issues:
        issue.message = redact_sensitive(issue.message)
        issue.suggestion = redact_sensitive(issue.suggestion)
        if issue.document_title is not None:
            issue.document_title = redact_sensitive(issue.document_title)
        if issue.document_id is not None:
            issue.document_id = redact_sensitive(issue.document_id)
        if issue.chunk_ids:
            issue.chunk_ids = [redact_sensitive(chunk_id) for chunk_id in issue.chunk_ids]
        if isinstance(issue.evidence, dict):
            issue.evidence = _redact_value(issue.evidence)  # type: ignore[assignment]


def _attach_block_snippets(issues: list[Issue], chunks_by_id: dict[str, Chunk]) -> None:
    """为块级确定性 issue 补充原文片段 ``evidence["text"]``。

    仅在非敏感类 issue 带 ``chunk_ids`` 且证据中既无 ``a`` / ``b`` 也无 ``text`` 时，
    取首个命中块的文本（先脱敏，超过 ``BLOCK_SNIPPET_MAX_CHARS`` 截断加省略号）
    写入证据。敏感类 issue 永不附带原文；证据字典先复制再替换，避免 issue 间共享
    可变对象。
    """
    for issue in issues:
        if issue.category == "sensitive" or not issue.chunk_ids:
            continue
        evidence = issue.evidence if isinstance(issue.evidence, dict) else {}
        if "a" in evidence or "b" in evidence or "text" in evidence:
            continue
        chunk = chunks_by_id.get(issue.chunk_ids[0])
        if chunk is None:
            continue
        text = redact_sensitive(chunk.text.strip())
        if not text:
            continue
        if len(text) > BLOCK_SNIPPET_MAX_CHARS:
            text = text[:BLOCK_SNIPPET_MAX_CHARS] + "…"
        new_evidence = dict(evidence)
        new_evidence["text"] = text
        issue.evidence = new_evidence


def run_check(
    documents: list[Document],
    config: KblintConfig,
    judge: Judge | None,
    source_label: str,
    now: date | None = None,
    progress: Callable[[str], None] | None = None,
) -> Report:
    """运行完整检查流水线并组装 :class:`Report`。

    ``judge`` 为 ``None`` 时运行确定性模式（矛盾候选全部 ``unverified``）；
    否则先 ``judge.check_ready()``，不可用时让 ``JudgeUnavailableError`` 向上抛出。
    ``progress`` 可为 ``None``，给出时按步骤收到简短中文消息。
    """
    if now is None:
        now = date.today()
    documents_by_id = {document.id: document for document in documents}
    chunks, chunks_by_id = _index_chunks(documents)

    _emit(progress, "确定性规则检查")
    det_issues = run_deterministic_rules(documents, config.rules, config, now)

    _emit(progress, "候选抽取")
    conflicts = _redact_candidates(
        sorted(
            find_conflict_candidates(documents, config.rules),
            key=lambda candidate: -candidate.similarity,
        )
    )
    paraphrases: list[Candidate] = []
    if judge is not None:
        paraphrases = _redact_candidates(
            sorted(
                find_paraphrase_candidates(documents, config.rules),
                key=lambda candidate: -candidate.similarity,
            )
        )
    merged = conflicts + paraphrases
    candidate_pairs_total = len(merged)
    listed = merged[: max(config.max_candidates, 0)]
    candidate_pairs_listed = len(listed)
    candidate_pairs_truncated = candidate_pairs_total - candidate_pairs_listed

    counters: dict[str, int] = {}
    pipeline_issues: list[Issue] = []
    pairs_judged = 0
    pairs_failed = 0
    pairs_unreviewed = 0
    stale_judged = 0
    stale_failed = 0
    duration_s = 0.0
    if judge is None:
        pipeline_issues = _issues_without_judge(
            listed,
            chunks_by_id,
            documents_by_id,
            counters,
        )
    else:
        judge_started = time.monotonic()
        judge.check_ready()
        candidate_budget = max(0, min(len(listed), judge.max_pairs))
        (
            pipeline_issues,
            pairs_judged,
            pairs_failed,
            pairs_unreviewed,
        ) = _review_candidates(
            listed,
            judge,
            chunks_by_id,
            documents_by_id,
            counters,
            progress,
        )
        stale_judged, stale_failed = _apply_stale_suggestions(
            det_issues,
            documents_by_id,
            judge,
            progress,
            max_calls=max(judge.max_pairs - candidate_budget, 0),
        )
        duration_s = round(time.monotonic() - judge_started, 3)

    _emit(progress, "计分组装")
    all_issues = [*det_issues, *pipeline_issues]
    _attach_block_snippets(all_issues, chunks_by_id)
    _sanitize_issues(all_issues)
    scoring = score_issues(
        all_issues,
        chunks=len(chunks),
        options=config.rules,
        documents=len(documents),
    )

    confirmed = sum(1 for issue in all_issues if issue.status == Status.CONFIRMED)
    unverified = sum(1 for issue in all_issues if issue.status == Status.UNVERIFIED)
    counts_by_severity = {severity.value: 0 for severity in Severity}
    counts_by_category = {category: 0 for category in CATEGORIES}
    for issue in all_issues:
        counts_by_severity[issue.severity.value] += 1
        counts_by_category[issue.category] = counts_by_category.get(issue.category, 0) + 1

    stats = RunStats(
        documents=len(documents),
        chunks=len(chunks),
        confirmed=confirmed,
        unverified=unverified,
        counts_by_severity=counts_by_severity,
        counts_by_category=counts_by_category,
        candidate_pairs_total=candidate_pairs_total,
        candidate_pairs_listed=candidate_pairs_listed,
        candidate_pairs_truncated=candidate_pairs_truncated,
    )
    judge_meta = JudgeMeta(
        enabled=judge is not None,
        model=judge.model if judge is not None else None,
        prompt_version=judge.prompt_version if judge is not None else "v1",
        pairs_judged=pairs_judged,
        pairs_failed=pairs_failed,
        pairs_unreviewed=pairs_unreviewed,
        stale_judged=stale_judged,
        stale_failed=stale_failed,
        duration_s=duration_s,
        cache_hits=getattr(judge, "cache_hits", 0) if judge is not None else 0,
    )
    return Report(
        tool_version=kblint.__version__,
        source_label=source_label,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        score=scoring.score,
        confirmed_penalty=scoring.confirmed_penalty,
        unverified_penalty=scoring.unverified_penalty,
        category_scores=scoring.category_scores,
        issues=all_issues,
        stats=stats,
        judge_meta=judge_meta,
    )
