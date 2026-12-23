"""指标渲染器：有/无判官结果、标记区间更新与检查。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import render_metrics


def _cat_stats() -> dict:
    return {"issues": 2, "defects": 2, "tp": 2, "matched": 2,
            "precision": 1.0, "recall": 1.0}


def _rules() -> dict:
    cats = ["duplicate", "stale", "noise", "metadata", "sensitive", "conflict"]
    by_cat = {c: _cat_stats() for c in cats}
    run = {"categories": cats, "issues": 12, "defects": 12, "tp": 12,
           "matched": 12, "precision": 1.0, "recall": 1.0, "by_category": by_cat}
    chk = {"categories": ["chunking"], "issues": 2, "defects": 2, "tp": 2,
           "matched": 2, "precision": 1.0, "recall": 1.0,
           "by_category": {"chunking": _cat_stats()}}
    clean = {**run, "issues": 0, "defects": 0, "tp": 0, "matched": 0}
    return {"schema": 1, "today": "2026-12-22", "datasets": {
        "clean": {"doc": clean},
        "dirty": {"doc": run, "chunks": chk, "splitter": chk},
        "mixed": {"doc": run}}}


def test_render_without_judge_and_scale(tmp_path):
    (tmp_path / "rules.json").write_text(json.dumps(_rules()), encoding="utf-8")
    text = render_metrics.render_metrics(tmp_path)
    assert "dirty / 文档" in text and "dirty / chunks.jsonl" in text
    assert "dirty / 类 Dify 切块器" in text and "clean / 文档" in text
    assert "判官实测尚未在本机完成" in text
    assert "python eval/run_judge_eval.py" in text
    assert "规模实测尚未在本机完成" in text
    assert "python eval/run_scale_eval.py" in text
    assert "自建合成集" in text and "非第三方基准" in text
    assert "eval/README.md" in text


def test_render_with_judge_and_scale(tmp_path):
    (tmp_path / "rules.json").write_text(json.dumps(_rules()), encoding="utf-8")
    (tmp_path / "judge.json").write_text(json.dumps({
        "schema": 1, "pairs_file": "eval/pairs/labeled.jsonl", "pairs": 120,
        "models": {"qwen3:4b": {"pairs": 120, "correct": 100, "accuracy": 0.8333,
                                  "precision": 0.8, "recall": 0.75, "unclear": 2,
                                  "failed": 0, "duration_s": 61.5,
                                  "by_kind": {}}}}), encoding="utf-8")
    (tmp_path / "scale.json").write_text(json.dumps({
        "schema": 1, "today": "2026-12-22", "documents": 200, "chunks": 1000,
        "no_judge": {"documents": 200, "chunks": 1000, "duration_s": 3.21,
                     "score": 71, "confirmed": 40, "unverified": 10, "issues": 50},
        "judge": {"model": "qwen3:4b", "duration_s": 95.4, "score": 74,
                  "confirmed": 42, "unverified": 8, "issues": 50,
                  "judge_calls": 100, "judge_failed": 0, "judge_unreviewed": 0,
                  "baseline_vram_mib": 900.0, "peak_vram_mib": 4200.0}}),
        encoding="utf-8")
    text = render_metrics.render_metrics(tmp_path)
    assert "qwen3:4b" in text
    assert "0.833" in text and "0.800" in text
    assert "1000 块" in text and "4200.0" in text
    assert "100" in text
    assert "判官实测尚未在本机完成" not in text
    assert "规模实测尚未在本机完成" not in text


def test_update_and_check_roundtrip(tmp_path):
    (tmp_path / "rules.json").write_text(json.dumps(_rules()), encoding="utf-8")
    readme = tmp_path / "README.md"
    readme.write_text(
        "# T\n\n<!-- metrics:start -->\n旧内容占位\n<!-- metrics:end -->\n\nend\n",
        encoding="utf-8")
    results = tmp_path / "results"
    results.mkdir()
    (results / "rules.json").write_text(json.dumps(_rules()), encoding="utf-8")
    rc = render_metrics.main(["--update", str(readme), "--results", str(results)])
    assert rc == 0
    updated = readme.read_text(encoding="utf-8")
    assert "旧内容占位" not in updated.split("<!-- metrics:start -->")[1].split("<!-- metrics:end -->")[0]
    assert updated.count("<!-- metrics:start -->") == 1
    assert render_metrics.main(["--check", str(readme), "--results", str(results)]) == 0
    readme.write_text(updated.replace("非第三方基准", "已改动"), encoding="utf-8")
    assert render_metrics.main(["--check", str(readme), "--results", str(results)]) == 1
