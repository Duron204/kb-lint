"""把合成评测集写入 ``eval/`` 目录。

用法::

    python eval/generate_goldset.py [--root PATH]

``write_all(root)`` 写出 ``root/goldset/{clean,dirty,mixed}/**`` 与
``root/pairs/labeled.jsonl``；内容完全确定性（UTF-8、LF 换行、无时间戳），
重复生成与已提交文件逐字节一致。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import goldset_lib

DATASET_NAMES = ("clean", "dirty", "mixed")


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def write_all(root: Path) -> None:
    """把三套合成库与标注候选对写到 ``root`` 下的 ``goldset/`` 与 ``pairs/``。"""
    root = Path(root)
    for name in DATASET_NAMES:
        data = goldset_lib.build_dataset(name)
        base = root / "goldset" / name
        for rel, text in data.items():
            _write_text(base / rel, text)
    pairs_text = "".join(
        json.dumps(pair, ensure_ascii=False) + "\n" for pair in goldset_lib.build_pairs()
    )
    _write_text(root / "pairs" / "labeled.jsonl", pairs_text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 kblint 评测 gold set 与标注候选对")
    parser.add_argument(
        "--root",
        default=str(Path(__file__).resolve().parent),
        help="输出根目录（默认：eval/ 目录）",
    )
    args = parser.parse_args(argv)
    write_all(Path(args.root))
    print(f"已生成评测数据：{Path(args.root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
