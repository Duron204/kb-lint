"""判官评测与规模评测：离线假判官测试 + 指标口径。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import run_judge_eval
import run_scale_eval

from kblint.judge.base import JudgeResult, JudgeUnavailableError


def test_compute_metrics_exact_values():
    pairs = [
        {"id": "1", "kind": "conflict", "label": "conflict"},
        {"id": "2", "kind": "conflict", "label": "conflict"},
        {"id": "3", "kind": "conflict", "label": "consistent"},
        {"id": "4", "kind": "conflict", "label": "consistent"},
        {"id": "5", "kind": "paraphrase", "label": "conflict"},
        {"id": "6", "kind": "paraphrase", "label": "consistent"},
    ]
    verdicts = ["conflict", "consistent", "conflict", "consistent",
                "unclear", None]
    m = run_judge_eval.compute_metrics(pairs, verdicts)
    # 命中：pair 1（conflict/conflict）与 pair 4（consistent/consistent）
    assert m["pairs"] == 6 and m["correct"] == 2
    assert m["accuracy"] == 0.3333
    assert m["unclear"] == 1 and m["failed"] == 1
    # 正类 conflict：预测 conflict 2 次（1 TP、1 FP），真 conflict 3 个（1 TP）
    assert m["precision"] == 0.5
    assert m["recall"] == 0.3333


class FakeJudge:
    model = "fake:1"
    prompt_version = "v1"
    max_pairs = 100
    cache_hits = 0

    def __init__(self, verdict: str) -> None:
        self.verdict = verdict
        self.calls = 0

    def check_ready(self) -> None:
        return None

    def review(self, kind, a_text, b_text):
        self.calls += 1
        return JudgeResult(verdict=self.verdict, reason="r", suggestion="")


class MissingJudge:
    def check_ready(self) -> None:
        raise JudgeUnavailableError("Ollama 中未找到模型 qwen3:4b，请先执行: ollama pull qwen3:4b")


def test_run_judge_eval_with_fake_judge(tmp_path):
    pairs = tmp_path / "pairs.jsonl"
    pairs.write_text(
        '{"id":"1","kind":"conflict","a_text":"A","b_text":"B","label":"conflict"}\n'
        '{"id":"2","kind":"conflict","a_text":"C","b_text":"D","label":"consistent"}\n',
        encoding="utf-8",
    )
    judge = FakeJudge("conflict")
    out = run_judge_eval.run_judge_eval(
        pairs, ["fake:1"], "http://unused", judge_factory=lambda model, base: judge)
    model = out["models"]["fake:1"]
    assert out["pairs"] == 2
    # verdict 全为 conflict：pair 1 命中（TP），pair 2 为假阳性；
    # precision = TP / 预测为 conflict 的对数 = 1 / 2，recall = TP / 真 conflict 对数 = 1 / 1。
    assert model["accuracy"] == 0.5 and model["precision"] == 0.5
    assert model["recall"] == 1.0 and model["correct"] == 1
    assert judge.calls == 2
    assert set(model["by_kind"]) == {"conflict"}


def test_run_judge_eval_propagates_unavailable():
    with pytest.raises(JudgeUnavailableError):
        run_judge_eval.run_judge_eval(
            ROOT / "eval" / "pairs" / "labeled.jsonl", ["qwen3:4b"],
            "http://unused", judge_factory=lambda model, base: MissingJudge())


def test_run_scale_eval_structure_with_fake_judge():
    judge = FakeJudge("consistent")
    vram = iter([1000.0, 1500.0, 2200.0, 1800.0])

    def sampler():
        try:
            return next(vram)
        except StopIteration:
            return 1800.0

    out = run_scale_eval.run_scale_eval(
        "fake:1", n_docs=4, chunks_per_doc=5,
        judge_factory=lambda model, base: judge, gpu_sampler=sampler)
    assert out["documents"] == 4 and out["chunks"] == 20
    nj = out["no_judge"]
    assert nj["chunks"] == 20 and nj["duration_s"] >= 0
    j = out["judge"]
    assert j["model"] == "fake:1"
    assert judge.calls >= 1
    assert j["judge_calls"] == judge.calls
    assert j["peak_vram_mib"] is not None and j["peak_vram_mib"] >= 1800.0


def test_run_scale_eval_without_judge_and_without_gpu():
    out = run_scale_eval.run_scale_eval(
        None, n_docs=2, chunks_per_doc=5, gpu_sampler=lambda: None)
    assert out["judge"] is None and out["chunks"] == 10


def test_scale_documents_shape():
    docs = run_scale_eval.build_scale_documents(10, 5)
    assert len(docs) == 10
    assert sum(len(d.chunks) for d in docs) == 50
    assert docs[0].id == "scale-doc-001"
