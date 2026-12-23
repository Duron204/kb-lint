"""规模评测：在 1000 块合成知识库上测量确定性规则耗时与（可选）判官模式耗时 / 显存。

用法::

    python eval/run_scale_eval.py [--out eval/results/scale.json]
    python eval/run_scale_eval.py --judge-model qwen3:4b [--base-url http://localhost:11434]
        [--out eval/results/scale.json]

评测口径：

- 固定基准日 ``EVAL_TODAY`` 与确定性配置 ``EVAL_CONFIG``，文档由
  ``goldset_lib.build_scale_documents(n_docs, chunks_per_doc)`` 生成（默认 200×5 = 1000 块）。
- ``no_judge`` 与 ``judge`` 两段都用 ``time.perf_counter()`` 实测 ``run_check`` 耗时。
- 判官模式用后台 daemon 线程按 0.2s 间隔采样 ``nvidia-smi`` 显存占用，运行结束后通过
  ``threading.Event`` 停止并 ``join(timeout=2)``；``peak_vram_mib`` 为所有采样的最大值，
  无采样或采样全为 ``None`` 时为 ``None``（不写 0）。
- 判官不可用（``JudgeUnavailableError``）时 CLI 在 stderr 打印原因并以退出码 2 结束，
  不写结果文件。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from goldset_lib import EVAL_CONFIG, EVAL_TODAY, build_scale_documents

from kblint.judge.base import JudgeUnavailableError
from kblint.judge.cache import Cache
from kblint.judge.ollama import OllamaJudge
from kblint.pipeline import run_check

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "eval" / "results" / "scale.json"
DEFAULT_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
VRAM_SAMPLE_INTERVAL_S = 0.2

__all__ = [
    "build_scale_documents",
    "main",
    "render_summary",
    "run_scale_eval",
    "sample_gpu_memory_mib",
    "write_results",
]


# ---------------------------------------------------------------------------
# 显存采样
# ---------------------------------------------------------------------------


def sample_gpu_memory_mib() -> float | None:
    """调用 nvidia-smi 读取当前 GPU 已用显存（MiB）；任何异常 / 非零退出返回 None。"""
    try:
        completed = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if completed.returncode != 0:
            return None
        lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
        if not lines:
            return None
        return float(lines[0])
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


# ---------------------------------------------------------------------------
# 规模评测
# ---------------------------------------------------------------------------


def _run_no_judge(documents: list, chunks: int) -> dict:
    """确定性规则模式：测量 ``run_check(..., judge=None)`` 的运行结果与耗时。"""
    started = time.perf_counter()
    report = run_check(
        documents,
        EVAL_CONFIG,
        None,
        "eval:scale",
        now=EVAL_TODAY,
    )
    duration_s = round(time.perf_counter() - started, 2)
    return {
        "documents": len(documents),
        "chunks": chunks,
        "duration_s": duration_s,
        "score": report.score,
        "confirmed": report.stats.confirmed,
        "unverified": report.stats.unverified,
        "issues": len(report.issues),
    }


def _run_with_judge(
    documents: list,
    judge_model: str,
    base_url: str,
    judge_factory,
    gpu_sampler,
) -> dict:
    """判官模式：带显存采样线程运行 ``run_check``，返回 judge 段结果。"""
    with tempfile.TemporaryDirectory(prefix="kblint-scale-eval-") as tmp:
        if judge_factory is None:
            judge = OllamaJudge(
                model=judge_model,
                base_url=base_url,
                max_pairs=100,
                cache=Cache(Path(tmp) / "cache.json"),
            )
        else:
            judge = judge_factory(judge_model, base_url)
        judge.check_ready()

        baseline = gpu_sampler()
        samples: list[float] = []
        samples_lock = threading.Lock()
        stop_event = threading.Event()

        def _collect(value: float | None) -> None:
            if value is None:
                return
            with samples_lock:
                samples.append(value)

        def _sample_loop() -> None:
            # 先立即采样一次，再按间隔采样，直到 stop_event 被置位。
            while True:
                _collect(gpu_sampler())
                if stop_event.wait(VRAM_SAMPLE_INTERVAL_S):
                    break

        sampler_thread = threading.Thread(
            target=_sample_loop,
            name="kblint-vram-sampler",
            daemon=True,
        )
        sampler_thread.start()
        started = time.perf_counter()
        try:
            report = run_check(
                documents,
                EVAL_CONFIG,
                judge,
                "eval:scale:judge",
                now=EVAL_TODAY,
            )
            duration_s = round(time.perf_counter() - started, 2)
        finally:
            stop_event.set()
            sampler_thread.join(timeout=2)
        # 运行短于采样间隔时线程只来得及采到基线后的第一个点，收尾再补采一次。
        _collect(gpu_sampler())

    with samples_lock:
        collected = list(samples)
    if baseline is not None:
        collected.append(baseline)
    peak = max(collected) if collected else None
    return {
        "model": judge_model,
        "duration_s": duration_s,
        "score": report.score,
        "confirmed": report.stats.confirmed,
        "unverified": report.stats.unverified,
        "issues": len(report.issues),
        "judge_calls": report.judge_meta.pairs_judged,
        "judge_failed": report.judge_meta.pairs_failed,
        "judge_unreviewed": report.judge_meta.pairs_unreviewed,
        "baseline_vram_mib": baseline,
        "peak_vram_mib": peak,
    }


def run_scale_eval(
    judge_model: str | None,
    *,
    base_url: str = DEFAULT_BASE_URL,
    n_docs: int = 200,
    chunks_per_doc: int = 5,
    judge_factory=None,
    gpu_sampler=sample_gpu_memory_mib,
) -> dict:
    """运行规模评测；``judge_model`` 为 None 时只运行确定性规则模式。"""
    documents = build_scale_documents(n_docs, chunks_per_doc)
    chunks = sum(len(document.chunks) for document in documents)
    no_judge = _run_no_judge(documents, chunks)
    judge_section = None
    if judge_model is not None:
        judge_section = _run_with_judge(
            documents,
            judge_model,
            base_url,
            judge_factory,
            gpu_sampler,
        )
    return {
        "schema": 1,
        "today": EVAL_TODAY.isoformat(),
        "documents": len(documents),
        "chunks": chunks,
        "no_judge": no_judge,
        "judge": judge_section,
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


def _vram_text(value: float | None) -> str:
    return "未采样" if value is None else f"{value:.0f} MiB"


def render_summary(result: dict) -> str:
    """把规模评测结果渲染成 Markdown 摘要。"""
    nj = result["no_judge"]
    lines = [
        f"文档数：{result['documents']}，总块数：{result['chunks']}（基准日 {result['today']}）",
        "",
        "| 模式 | Score | Confirmed | Unverified | Issues | 耗时(s) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        (
            f"| 无判官 | {nj['score']} | {nj['confirmed']} | {nj['unverified']} | "
            f"{nj['issues']} | {nj['duration_s']:.2f} |"
        ),
    ]
    judge_section = result["judge"]
    if judge_section is not None:
        lines.append(
            f"| 判官 {judge_section['model']} | {judge_section['score']} | "
            f"{judge_section['confirmed']} | {judge_section['unverified']} | "
            f"{judge_section['issues']} | {judge_section['duration_s']:.2f} |"
        )
        lines.append("")
        lines.append(
            f"判官调用：{judge_section['judge_calls']} 对其他（失败 "
            f"{judge_section['judge_failed']}，未复核 {judge_section['judge_unreviewed']}）；"
            f"基线显存 {_vram_text(judge_section['baseline_vram_mib'])}，"
            f"峰值显存 {_vram_text(judge_section['peak_vram_mib'])}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="在 1000 块合成知识库上运行 kblint 规模评测")
    parser.add_argument(
        "--judge-model",
        default=None,
        help="启用判官模式时使用的 Ollama 模型名（默认不启用判官）",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        help="Ollama 服务地址（默认：环境变量 OLLAMA_BASE_URL 或 http://localhost:11434）",
    )
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT),
        help="结果 JSON 输出路径（默认：eval/results/scale.json，相对仓库根解析）",
    )
    args = parser.parse_args(argv)
    try:
        result = run_scale_eval(args.judge_model, base_url=args.base_url)
    except JudgeUnavailableError as exc:
        print(f"判官不可用：{exc}", file=sys.stderr)
        sys.exit(2)
    write_results(result, Path(args.out))
    print(render_summary(result))
    print(f"\n已写入规模评测结果：{Path(args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
