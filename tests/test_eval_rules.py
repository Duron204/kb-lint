"""规则评测：匹配/计分单元测试 + goldset 集成门槛 + 提交结果防漂移。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import run_rules_eval

from kblint.models import CATEGORIES, Issue


def _issue(**kw) -> Issue:
    base = {
        "rule_id": "KB-TEST-001", "category": "duplicate", "severity": "major",
        "status": "confirmed", "message": "x",
    }
    base.update(kw)
    return Issue(**base)


def _defect(**kw) -> dict:
    base = {"id": "d1", "category": "duplicate", "rule_ids": ["KB-TEST-001"],
            "document_id": "a.md", "chunk_id": None}
    base.update(kw)
    return base


def test_issue_matches_defect_modes():
    assert run_rules_eval.issue_matches_defect(_issue(document_id="a.md"), _defect())
    assert run_rules_eval.issue_matches_defect(
        _issue(document_id=None, chunk_ids=["a.md#0"]), _defect())
    assert not run_rules_eval.issue_matches_defect(_issue(document_id="b.md"), _defect())
    chunk_defect = _defect(chunk_id="c#1", document_id="c")
    assert run_rules_eval.issue_matches_defect(
        _issue(document_id="c", chunk_ids=["c#0", "c#1"]), chunk_defect)
    assert not run_rules_eval.issue_matches_defect(
        _issue(document_id="c", chunk_ids=["c#0"]), chunk_defect)
    assert not run_rules_eval.issue_matches_defect(
        _issue(category="stale", document_id="a.md"), _defect())


def test_score_run_vacuous_and_partial():
    empty = run_rules_eval.score_run([], [], ["duplicate"])
    assert empty["precision"] == 1.0 and empty["recall"] == 1.0
    hit = run_rules_eval.score_run(
        [_issue(document_id="a.md")], [_defect()], ["duplicate"])
    assert hit["precision"] == 1.0 and hit["recall"] == 1.0
    miss = run_rules_eval.score_run(
        [_issue(document_id="x.md")], [_defect()], ["duplicate"])
    assert miss["precision"] == 0.0 and miss["recall"] == 0.0
    half = run_rules_eval.score_run(
        [_issue(document_id="a.md"), _issue(document_id="x.md")],
        [_defect(), _defect(id="d2", document_id="y.md")], ["duplicate"])
    assert half["precision"] == 0.5 and half["recall"] == 0.5


def test_goldset_thresholds():
    result = run_rules_eval.evaluate_goldset(ROOT / "eval" / "goldset")
    clean = result["datasets"]["clean"]["doc"]
    assert clean["issues"] == 0
    dirty = result["datasets"]["dirty"]
    for cat in CATEGORIES:
        if cat == "chunking":
            continue
        stats = dirty["doc"]["by_category"][cat]
        assert stats["precision"] >= 0.95, (cat, stats)
        assert stats["recall"] >= 0.95, (cat, stats)
    assert dirty["chunks"]["by_category"]["chunking"]["defects"] >= 10
    assert dirty["splitter"]["by_category"]["chunking"]["defects"] >= 3
    for run_name in ("chunks", "splitter"):
        stats = dirty[run_name]["by_category"]["chunking"]
        assert stats["precision"] >= 0.9, (run_name, stats)
        assert stats["recall"] >= 0.9, (run_name, stats)
    mixed = result["datasets"]["mixed"]["doc"]
    for cat, stats in mixed["by_category"].items():
        if stats["defects"]:
            assert stats["precision"] >= 0.9, (cat, stats)
            assert stats["recall"] >= 0.9, (cat, stats)


def test_committed_results_match_evaluator():
    committed = json.loads((ROOT / "eval" / "results" / "rules.json").read_text(encoding="utf-8"))
    fresh = run_rules_eval.evaluate_goldset(ROOT / "eval" / "goldset")
    assert committed == fresh
