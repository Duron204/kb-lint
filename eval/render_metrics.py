"""把评测结果 JSON 渲染成 README 的「实测数据」Markdown 区块，并支持写入 / 校验标记区间。

用法::

    python eval/render_metrics.py --update README.md
    python eval/render_metrics.py --check README.md

- ``render_metrics(results_dir)``：纯函数，只依赖 ``results_dir`` 下的
  ``rules.json``（必需）与 ``judge.json`` / ``scale.json``（可选），输出稳定可重复；
- ``--update``：把 README 中 ``<!-- metrics:start -->`` 与 ``<!-- metrics:end -->``
  两行之间的内容整段替换为渲染结果（保留标记行本身），找不到标记时报错退出 1；
- ``--check``：一致时打印 ``metrics up to date`` 并退出 0，不一致时打印 unified diff
  并退出 1；
- ``--results`` 默认 ``<仓库根>/eval/results``，相对路径按仓库根解析，不依赖 cwd。
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESULTS = ROOT / "eval" / "results"

START_MARKER = "<!-- metrics:start -->"
END_MARKER = "<!-- metrics:end -->"
BLOCK_RE = re.compile(
    re.escape(START_MARKER) + r"(.*?)" + re.escape(END_MARKER),
    re.DOTALL,
)

# 确定性规则结果表的展示顺序：(数据集, 运行名, 展示标签)。
RUN_LABELS: list[tuple[str, str, str]] = [
    ("dirty", "doc", "dirty / 文档"),
    ("dirty", "chunks", "dirty / chunks.jsonl"),
    ("dirty", "splitter", "dirty / 类 Dify 切块器"),
    ("mixed", "doc", "mixed / 文档"),
    ("clean", "doc", "clean / 文档"),
]

CATEGORY_LABELS: dict[str, str] = {
    "duplicate": "duplicate 重复",
    "stale": "stale 过期",
    "chunking": "chunking 切块断裂",
    "noise": "noise 编码噪声",
    "metadata": "metadata 缺失元数据",
    "sensitive": "sensitive 敏感信息",
    "conflict": "conflict 矛盾候选",
}

DISCLAIMER = (
    "> 以上为自建合成集（`eval/goldset`）实测结果，非第三方基准；"
    "评测方法、指标口径与局限见 [eval/README.md](eval/README.md)。"
)


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _score(value: Any) -> str:
    return f"{float(value):.3f}"


def _render_rules(rules: dict[str, Any]) -> list[str]:
    """确定性规则总体表 + ``dirty / 文档`` 按类明细表。"""
    datasets = rules.get("datasets", {})
    lines = [
        "### 确定性规则（precision / recall）",
        "",
        "| 运行 | Issues | Defects | Precision | Recall |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for dataset_name, run_name, label in RUN_LABELS:
        stats = datasets.get(dataset_name, {}).get(run_name)
        if stats is None:
            continue
        lines.append(
            f"| {label} | {stats['issues']} | {stats['defects']} | "
            f"{_score(stats['precision'])} | {_score(stats['recall'])} |"
        )
    lines.append("")

    by_category = datasets.get("dirty", {}).get("doc", {}).get("by_category", {})
    lines.extend(
        [
            "dirty / 文档 按类明细：",
            "",
            "| 类别 | Issues | Defects | Precision | Recall |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for category, stats in by_category.items():
        label = CATEGORY_LABELS.get(category, category)
        lines.append(
            f"| {label} | {stats['issues']} | {stats['defects']} | "
            f"{_score(stats['precision'])} | {_score(stats['recall'])} |"
        )
    return lines


def _render_judge(judge: dict[str, Any] | None) -> list[str]:
    """判官评测表；无结果时给出未完成说明与复现命令。"""
    if judge is None:
        return [
            "### 判官（本地 Ollama）",
            "",
            (
                "判官实测尚未在本机完成：尚未用本地 Ollama 在标注候选对上跑完评测，"
                "因此不展示判官准确率数字。复现命令："
            ),
            "",
            "```bash",
            "python eval/run_judge_eval.py --models qwen3:4b",
            "```",
        ]
    lines = [
        "### 判官（本地 Ollama）",
        "",
        "| 模型 | 对数 | Accuracy | Precision | Recall | Unclear | Failed | 耗时(秒) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for model, metrics in judge.get("models", {}).items():
        lines.append(
            f"| {model} | {metrics['pairs']} | {_score(metrics['accuracy'])} | "
            f"{_score(metrics['precision'])} | {_score(metrics['recall'])} | "
            f"{metrics['unclear']} | {metrics['failed']} | "
            f"{float(metrics['duration_s']):.1f} |"
        )
    return lines


def _render_scale(scale: dict[str, Any] | None) -> list[str]:
    """规模评测表：无判官行总是输出；判官行缺失时明确说明并给出复现命令。"""
    if scale is None:
        return [
            "### 规模评测（1000 块）",
            "",
            "规模实测尚未在本机完成。复现命令：",
            "",
            "```bash",
            "python eval/run_scale_eval.py",
            "```",
        ]
    judge = scale.get("judge")
    lines = [
        (
            f"### 规模评测（{scale.get('documents', '—')} 篇文档 / "
            f"{scale.get('chunks', '—')} 块，基准日 {scale.get('today', '—')}）"
        ),
        "",
        "| 模式 | 耗时(秒) | 健康分 | 已确认 | 待复核 | judge 调用次数 | 峰值显存(MiB) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    no_judge = scale["no_judge"]
    lines.append(
        f"| 未启用判官 | {float(no_judge['duration_s']):.1f} | {no_judge['score']} | "
        f"{no_judge['confirmed']} | {no_judge['unverified']} | — | — |"
    )
    if judge is None:
        lines.extend(
            [
                "",
                "带判官规模实测尚未在本机完成：需要本地 Ollama 与已拉取的模型。复现命令：",
                "",
                "```bash",
                "python eval/run_scale_eval.py --judge-model qwen3:4b",
                "```",
            ]
        )
        return lines
    peak_vram = judge.get("peak_vram_mib")
    peak_text = "—" if peak_vram is None else f"{float(peak_vram):.1f}"
    lines.append(
        f"| {judge['model']} | {float(judge['duration_s']):.1f} | {judge['score']} | "
        f"{judge['confirmed']} | {judge['unverified']} | {judge['judge_calls']} | "
        f"{peak_text} |"
    )
    return lines


def render_metrics(results_dir: Path) -> str:
    """读取 ``results_dir`` 下的评测结果，返回不含标记行的 Markdown 区块。"""
    results_dir = Path(results_dir)
    rules_path = results_dir / "rules.json"
    if not rules_path.is_file():
        raise FileNotFoundError(f"找不到规则评测结果：{rules_path}")
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    judge = _load_json(results_dir / "judge.json")
    scale = _load_json(results_dir / "scale.json")

    lines: list[str] = []
    lines.extend(_render_rules(rules))
    lines.append("")
    lines.extend(_render_judge(judge))
    lines.append("")
    lines.extend(_render_scale(scale))
    lines.append("")
    lines.append(DISCLAIMER)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 标记区间更新 / 校验与 CLI
# ---------------------------------------------------------------------------


def _current_block(readme_text: str) -> str | None:
    """返回标记区间内的当前内容（去掉首尾换行）；标记缺失时返回 None。"""
    match = BLOCK_RE.search(readme_text)
    if match is None:
        return None
    return match.group(1).strip("\n")


def _replace_block(readme_text: str, block: str) -> str:
    """把标记区间整段替换为 ``block``，保留两行标记本身。"""
    return BLOCK_RE.sub(
        lambda match: f"{START_MARKER}\n{block}\n{END_MARKER}",
        readme_text,
        count=1,
    )


def _resolve_results(value: str) -> Path:
    """``--results`` 的相对路径按仓库根解析，不依赖 cwd。"""
    path = Path(value)
    if not path.is_absolute():
        path = ROOT / path
    return path


def _unified_diff(readme_path: Path, current: str, expected: str) -> str:
    diff = difflib.unified_diff(
        current.splitlines(keepends=True),
        expected.splitlines(keepends=True),
        fromfile=f"{readme_path}（当前）",
        tofile=f"{readme_path}（渲染结果）",
    )
    return "".join(diff)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="渲染 README 的实测数据区块（--update 写入，--check 校验）"
    )
    parser.add_argument("--update", metavar="README", help="把渲染结果写入该 README 的标记区间")
    parser.add_argument("--check", metavar="README", help="校验该 README 的标记区间是否最新")
    parser.add_argument(
        "--results",
        default=str(DEFAULT_RESULTS),
        help="评测结果目录（默认：eval/results，相对仓库根解析）",
    )
    parser.add_argument("--quiet", action="store_true", help="不打印成功提示")
    args = parser.parse_args(argv)

    if (args.update is None) == (args.check is None):
        parser.error("必须且只能指定 --update 或 --check 之一")

    results_dir = _resolve_results(args.results)
    try:
        block = render_metrics(results_dir)
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    if args.update is not None:
        readme_path = Path(args.update)
        try:
            text = readme_path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"错误：无法读取 README：{readme_path}：{exc}", file=sys.stderr)
            return 1
        if _current_block(text) is None:
            print(
                f"错误：README 中找不到 {START_MARKER} / {END_MARKER} 标记：{readme_path}",
                file=sys.stderr,
            )
            return 1
        updated = _replace_block(text, block)
        if updated != text:
            try:
                readme_path.write_text(updated, encoding="utf-8", newline="\n")
            except OSError as exc:
                print(f"错误：无法写入 README：{readme_path}：{exc}", file=sys.stderr)
                return 1
        if not args.quiet:
            print(f"已更新 {readme_path} 的实测数据区块")
        return 0

    readme_path = Path(args.check)
    try:
        text = readme_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"错误：无法读取 README：{readme_path}：{exc}", file=sys.stderr)
        return 1
    current = _current_block(text)
    if current is None:
        print(
            f"错误：README 中找不到 {START_MARKER} / {END_MARKER} 标记：{readme_path}",
            file=sys.stderr,
        )
        return 1
    expected = block.strip("\n")
    if current == expected:
        if not args.quiet:
            print("metrics up to date")
        return 0
    diff = _unified_diff(readme_path, current, expected)
    if diff:
        sys.stdout.write(diff if diff.endswith("\n") else diff + "\n")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
