"""判官评测：在 120 对标注候选上运行本地 Ollama 判官，统计准确率 / 精确率 / 召回率。

用法::

    python eval/run_judge_eval.py [--pairs eval/pairs/labeled.jsonl]
        [--models qwen3:4b,qwen3:8b] [--base-url http://localhost:11434]
        [--out eval/results/judge.json]

评测口径：

- ``compute_metrics``：``accuracy`` = ``verdict == label`` 的比例（``"unclear"`` 与
  ``None`` 计入错误）；正类为 ``label == "conflict"``，``precision = TP / 预测为
  conflict 的对数``、``recall = TP / 标注为 conflict 的对数``，分母为 0 记 0.0；
  浮点统一 ``round(x, 4)``。
- 每个模型使用全新临时目录下的 ``Cache``，保证每次真实调用模型、不吃缓存；
  逐个模型先 ``check_ready()``，不可用时向上抛出 ``JudgeUnavailableError``。
- 结果 JSON 除 ``duration_s``（该模型实测耗时，``round(x, 2)``）外无易变字段，
  使用 ``ensure_ascii=False, indent=2`` 且末尾换行。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kblint.judge.base import JudgeUnavailableError
from kblint.judge.cache import Cache
from kblint.judge.ollama import OllamaJudge

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PAIRS = ROOT / "eval" / "pairs" / "labeled.jsonl"
DEFAULT_OUT = ROOT / "eval" / "results" / "judge.json"
DEFAULT_MODELS = "qwen3:4b,qwen3:8b"
DEFAULT_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")


# ---------------------------------------------------------------------------
# 指标
# ---------------------------------------------------------------------------


def _ratio(numerator: int, denominator: int) -> float:
    """分母为 0 记 0.0，否则保留 4 位小数。"""
    if denominator == 0:
        return 0.0
    return round(numerator / denominator, 4)


def compute_metrics(pairs: list[dict], verdicts: list[str | None]) -> dict:
    """按逐对 verdict 计算准确率与 conflict 正类的精确率 / 召回率。"""
    correct = 0
    for pair, verdict in zip(pairs, verdicts, strict=True):
        label = pair.get("label")
        if label is not None and verdict == label:
            correct += 1
    unclear = sum(1 for verdict in verdicts if verdict == "unclear")
    failed = sum(1 for verdict in verdicts if verdict is None)
    predicted_conflict = sum(1 for verdict in verdicts if verdict == "conflict")
    actual_conflict = sum(1 for pair in pairs if pair.get("label") == "conflict")
    true_positive = sum(
        1
        for pair, verdict in zip(pairs, verdicts, strict=True)
        if pair.get("label") == "conflict" and verdict == "conflict"
    )
    return {
        "pairs": len(pairs),
        "correct": correct,
        "accuracy": _ratio(correct, len(pairs)),
        "precision": _ratio(true_positive, predicted_conflict),
        "recall": _ratio(true_positive, actual_conflict),
        "unclear": unclear,
        "failed": failed,
    }


# ---------------------------------------------------------------------------
# 评测运行
# ---------------------------------------------------------------------------


def load_pairs(path: Path) -> list[dict]:
    """读取 JSONL 标注候选对（跳过空行）。"""
    pairs: list[dict] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        pairs.append(json.loads(line))
    return pairs


def _display_path(path: Path) -> str:
    """仓库内路径显示为相对仓库根的 POSIX 路径，其余原样返回。"""
    try:
        return Path(path).resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def _kinds(pairs: list[dict]) -> list[str]:
    """按首次出现顺序返回 pairs 中出现的 kind 列表。"""
    kinds: list[str] = []
    for pair in pairs:
        kind = pair.get("kind")
        if kind not in kinds:
            kinds.append(kind)
    return kinds


def _by_kind(pairs: list[dict], verdicts: list[str | None]) -> dict:
    """按 kind 分组，各自用与顶层相同的口径计算指标。"""
    by_kind: dict[str, dict] = {}
    for kind in _kinds(pairs):
        kind_pairs = [pair for pair in pairs if pair.get("kind") == kind]
        kind_verdicts = [
            verdict for pair, verdict in zip(pairs, verdicts, strict=True)
            if pair.get("kind") == kind
        ]
        by_kind[kind] = compute_metrics(kind_pairs, kind_verdicts)
    return by_kind


def _evaluate_model(
    pairs: list[dict],
    model: str,
    base_url: str,
    judge_factory,
) -> dict:
    """在单个模型上逐对调用判官；使用全新临时目录的 Cache 避免缓存命中。"""
    with tempfile.TemporaryDirectory(prefix="kblint-judge-eval-") as tmp:
        if judge_factory is None:
            judge = OllamaJudge(
                model=model,
                base_url=base_url,
                cache=Cache(Path(tmp) / "cache.json"),
            )
        else:
            judge = judge_factory(model, base_url)
        started = time.perf_counter()
        judge.check_ready()
        verdicts: list[str | None] = []
        for pair in pairs:
            result = judge.review(pair["kind"], pair["a_text"], pair["b_text"])
            verdicts.append(None if result is None else result.verdict)
        duration_s = round(time.perf_counter() - started, 2)
    entry = compute_metrics(pairs, verdicts)
    entry["duration_s"] = duration_s
    entry["by_kind"] = _by_kind(pairs, verdicts)
    return entry


def run_judge_eval(
    pairs_path: Path,
    models: list[str],
    base_url: str,
    judge_factory=None,
) -> dict:
    """依次对每个模型运行判官评测，返回可直接序列化的结果字典。"""
    pairs_path = Path(pairs_path)
    pairs = load_pairs(pairs_path)
    model_results: dict[str, dict] = {}
    for model in models:
        model_results[model] = _evaluate_model(pairs, model, base_url, judge_factory)
    return {
        "schema": 1,
        "pairs_file": _display_path(pairs_path),
        "pairs": len(pairs),
        "models": model_results,
    }


# ---------------------------------------------------------------------------
# 输出与 CLI
# ---------------------------------------------------------------------------


def write_results(result: dict, path: Path) -> None:
    """把结果写成确定性 JSON（UTF-8、ensure_ascii=False、indent=2 + 末尾换行）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    path.write_bytes(text.encode("utf-8"))


def render_summary(result: dict) -> str:
    """把评测结果渲染成 Markdown 摘要表。"""
    lines = [
        "| 模型 | Pairs | Correct | Accuracy | Precision | Recall | Unclear | Failed | 耗时(s) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for model, metrics in result["models"].items():
        lines.append(
            f"| {model} | {metrics['pairs']} | {metrics['correct']} | "
            f"{metrics['accuracy']:.3f} | {metrics['precision']:.3f} | "
            f"{metrics['recall']:.3f} | {metrics['unclear']} | "
            f"{metrics['failed']} | {metrics['duration_s']:.2f} |"
        )
    return "\n".join(lines)


def _parse_models(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="在标注候选对上评测本地 Ollama 判官")
    parser.add_argument(
        "--pairs",
        default=str(DEFAULT_PAIRS),
        help="标注候选对 JSONL 路径（默认：eval/pairs/labeled.jsonl，相对仓库根解析）",
    )
    parser.add_argument(
        "--models",
        default=DEFAULT_MODELS,
        help="逗号分隔的模型名列表（默认：qwen3:4b,qwen3:8b）",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        help="Ollama 服务地址（默认：环境变量 OLLAMA_BASE_URL 或 http://localhost:11434）",
    )
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT),
        help="结果 JSON 输出路径（默认：eval/results/judge.json，相对仓库根解析）",
    )
    args = parser.parse_args(argv)
    try:
        result = run_judge_eval(
            Path(args.pairs), _parse_models(args.models), args.base_url
        )
    except JudgeUnavailableError as exc:
        print(f"判官不可用：{exc}", file=sys.stderr)
        sys.exit(2)
    write_results(result, Path(args.out))
    print(render_summary(result))
    print(f"\n已写入判官评测结果：{Path(args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
