"""确定性规则评测：在合成 gold set 上运行 kblint，计算精确率 / 召回率并输出基线结果。

用法::

    python eval/run_rules_eval.py [--goldset eval/goldset] [--out eval/results/rules.json]

评测口径：

- ``issue_matches_defect``：issue 与缺陷须同类别；块级缺陷（``chunk_id`` 非空）要求
  issue 的 ``chunk_ids`` 命中该块；文档级缺陷要求 issue 指向该文档（``document_id``
  相等，或任一 ``chunk_ids`` 为 ``<document_id>#<序号>``）。
- ``score_run``：只看指定类别的 issue / 缺陷；``tp`` 为命中 ≥ 1 个缺陷的 issue 数，
  ``matched`` 为被 ≥ 1 个 issue 命中的缺陷数；issues 为 0 时 precision 记 1.0，
  defects 为 0 时 recall 记 1.0；浮点统一 ``round(x, 4)``。
- 结果完全确定性：基准日固定为 ``EVAL_TODAY``，不含时间戳，JSON 使用
  ``ensure_ascii=False, indent=2`` 且末尾换行，重跑与已提交文件逐字节一致。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import goldset_lib

from kblint.connectors.files import FilesConnector, split_dify_like
from kblint.models import CATEGORIES, Chunk, Document, Issue
from kblint.pipeline import run_check

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GOLDSET = ROOT / "eval" / "goldset"
DEFAULT_OUT = ROOT / "eval" / "results" / "rules.json"

NON_CHUNKING_CATEGORIES = [category for category in CATEGORIES if category != "chunking"]
CHUNKING_CATEGORIES = ["chunking"]

# stdout 摘要表的固定展示顺序：(数据集, 运行名, 展示标签)。
RUN_LABELS: list[tuple[str, str, str]] = [
    ("clean", "doc", "clean / 文档"),
    ("dirty", "doc", "dirty / 文档"),
    ("dirty", "chunks", "dirty / chunks.jsonl"),
    ("dirty", "splitter", "dirty / 类 Dify 切块器"),
    ("mixed", "doc", "mixed / 文档"),
]


# ---------------------------------------------------------------------------
# 匹配与计分
# ---------------------------------------------------------------------------


def issue_matches_defect(issue: Issue, defect: dict) -> bool:
    """判断一条 issue 是否命中一个标注缺陷（先比类别，再比块 / 文档定位）。"""
    if issue.category != defect.get("category"):
        return False
    chunk_id = defect.get("chunk_id")
    if chunk_id:
        return chunk_id in issue.chunk_ids
    document_id = defect.get("document_id")
    if not document_id:
        return False
    if issue.document_id == document_id:
        return True
    return any(
        chunk_id == document_id or chunk_id.startswith(f"{document_id}#")
        for chunk_id in issue.chunk_ids
    )


def _ratio(numerator: int, denominator: int) -> float:
    """精确率 / 召回率：分母为 0 时记 1.0（空集合视为完全命中），否则保留 4 位小数。"""
    if denominator == 0:
        return 1.0
    return round(numerator / denominator, 4)


def _score_group(issues: list[Issue], defects: list[dict]) -> dict:
    """对一组 issue 与缺陷计分，返回不含类别的统计字典。"""
    hits_per_issue = [
        [index for index, defect in enumerate(defects) if issue_matches_defect(issue, defect)]
        for issue in issues
    ]
    tp = sum(1 for hits in hits_per_issue if hits)
    matched = len({index for hits in hits_per_issue for index in hits})
    return {
        "issues": len(issues),
        "defects": len(defects),
        "tp": tp,
        "matched": matched,
        "precision": _ratio(tp, len(issues)),
        "recall": _ratio(matched, len(defects)),
    }


def score_run(issues: list[Issue], defects: list[dict], categories: list[str]) -> dict:
    """只统计 ``categories`` 内的 issue / 缺陷，返回总体与按类指标。

    ``by_category`` 始终包含 ``categories`` 中的每一类（即使该类 0 issue 0 缺陷）。
    """
    selected_categories = list(categories)
    allowed = set(selected_categories)
    selected_issues = [issue for issue in issues if issue.category in allowed]
    selected_defects = [defect for defect in defects if defect.get("category") in allowed]
    overall = _score_group(selected_issues, selected_defects)
    by_category = {
        category: _score_group(
            [issue for issue in selected_issues if issue.category == category],
            [defect for defect in selected_defects if defect.get("category") == category],
        )
        for category in selected_categories
    }
    return {
        "categories": selected_categories,
        "issues": overall["issues"],
        "defects": overall["defects"],
        "tp": overall["tp"],
        "matched": overall["matched"],
        "precision": overall["precision"],
        "recall": overall["recall"],
        "by_category": by_category,
    }


# ---------------------------------------------------------------------------
# gold set 评测运行
# ---------------------------------------------------------------------------


def _load_defects_payload(dataset_dir: Path) -> dict:
    return json.loads((dataset_dir / "defects.json").read_text(encoding="utf-8"))


def _run_doc_eval(dataset_name: str, dataset_dir: Path, categories: list[str]) -> dict:
    """普通文档运行：``docs/`` 经 FilesConnector 读入后走 ``run_check``。"""
    documents = FilesConnector(dataset_dir / "docs").fetch()
    report = run_check(
        documents,
        goldset_lib.EVAL_CONFIG,
        None,
        f"eval:{dataset_name}:doc",
        now=goldset_lib.EVAL_TODAY,
    )
    payload = _load_defects_payload(dataset_dir)
    defects = [defect for defect in payload["defects"] if defect.get("chunk_id") is None]
    return score_run(report.issues, defects, categories)


def _run_chunks_eval(dataset_name: str, dataset_dir: Path) -> dict:
    """chunks.jsonl 运行：直接读块级数据，只评 ``chunking``。"""
    documents = FilesConnector(dataset_dir / "chunks.jsonl").fetch()
    report = run_check(
        documents,
        goldset_lib.EVAL_CONFIG,
        None,
        f"eval:{dataset_name}:chunks",
        now=goldset_lib.EVAL_TODAY,
    )
    payload = _load_defects_payload(dataset_dir)
    defects = [defect for defect in payload["defects"] if defect.get("chunk_id")]
    return score_run(report.issues, defects, list(CHUNKING_CATEGORIES))


def _load_splitter_documents(splitter_dir: Path) -> list[Document]:
    """把 ``splitter_docs/*.md`` 按文件名排序、用 ``split_dify_like`` 切块构造文档。

    正文原样交给切块器（默认 max_chars=500、overlap=50），块 id 为
    ``<文件名>#<序号>``，文档 id 为文件名，保证与 ``splitter_defects`` 对齐且顺序确定。
    """
    documents: list[Document] = []
    for path in sorted(splitter_dir.glob("*.md"), key=lambda item: item.name):
        text = path.read_text(encoding="utf-8")
        pieces = split_dify_like(text)
        chunks = [
            Chunk(
                id=f"{path.name}#{index}",
                document_id=path.name,
                text=piece,
                position=index,
            )
            for index, piece in enumerate(pieces)
        ]
        documents.append(Document(id=path.name, text=text, chunks=chunks))
    return documents


def _run_splitter_eval(dataset_name: str, dataset_dir: Path) -> dict:
    """类 Dify 切块器运行：对切块结果只评 ``chunking``。"""
    documents = _load_splitter_documents(dataset_dir / "splitter_docs")
    report = run_check(
        documents,
        goldset_lib.EVAL_CONFIG,
        None,
        f"eval:{dataset_name}:splitter",
        now=goldset_lib.EVAL_TODAY,
    )
    payload = _load_defects_payload(dataset_dir)
    return score_run(report.issues, payload["splitter_defects"], list(CHUNKING_CATEGORIES))


def evaluate_goldset(goldset_dir: Path) -> dict:
    """对 gold set 三个数据集运行规则评测，返回可直接序列化的结果字典。"""
    goldset_dir = Path(goldset_dir)
    clean_dir = goldset_dir / "clean"
    dirty_dir = goldset_dir / "dirty"
    mixed_dir = goldset_dir / "mixed"
    return {
        "schema": 1,
        "today": goldset_lib.EVAL_TODAY.isoformat(),
        "datasets": {
            "clean": {
                "doc": _run_doc_eval("clean", clean_dir, list(CATEGORIES)),
            },
            "dirty": {
                "doc": _run_doc_eval("dirty", dirty_dir, list(NON_CHUNKING_CATEGORIES)),
                "chunks": _run_chunks_eval("dirty", dirty_dir),
                "splitter": _run_splitter_eval("dirty", dirty_dir),
            },
            "mixed": {
                "doc": _run_doc_eval("mixed", mixed_dir, list(NON_CHUNKING_CATEGORIES)),
            },
        },
    }


# ---------------------------------------------------------------------------
# 输出与 CLI
# ---------------------------------------------------------------------------


def _format_row(label: str, stats: dict) -> str:
    return (
        f"| {label} | {stats['issues']} | {stats['defects']} | "
        f"{stats['tp']} | {stats['matched']} | "
        f"{stats['precision']:.3f} | {stats['recall']:.3f} |"
    )


def render_summary(result: dict) -> str:
    """把评测结果渲染成 Markdown 摘要表（总体 + dirty 文档按类明细）。"""
    header = [
        "| 运行 | Issues | Defects | TP | Matched | Precision | Recall |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    lines = list(header)
    for dataset_name, run_name, label in RUN_LABELS:
        lines.append(_format_row(label, result["datasets"][dataset_name][run_name]))
    lines.append("")
    lines.append("| dirty / 文档 类别 | Issues | Defects | TP | Matched | Precision | Recall |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    dirty_doc = result["datasets"]["dirty"]["doc"]
    for category, stats in dirty_doc["by_category"].items():
        lines.append(_format_row(category, stats))
    return "\n".join(lines)


def write_results(result: dict, path: Path) -> None:
    """把结果写成确定性 JSON（UTF-8、LF、ensure_ascii=False、indent=2 + 末尾换行）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    path.write_bytes(text.encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="在合成 gold set 上运行 kblint 确定性规则评测")
    parser.add_argument(
        "--goldset",
        default=str(DEFAULT_GOLDSET),
        help="gold set 根目录（默认：eval/goldset，相对仓库根解析）",
    )
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT),
        help="结果 JSON 输出路径（默认：eval/results/rules.json，相对仓库根解析）",
    )
    args = parser.parse_args(argv)
    result = evaluate_goldset(Path(args.goldset))
    write_results(result, Path(args.out))
    print(render_summary(result))
    print(f"\n已写入评测结果：{Path(args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
