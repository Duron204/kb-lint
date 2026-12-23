"""评测集生成器的结构、确定性与干净库零误报校验。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import generate_goldset
import goldset_lib

from kblint.connectors.files import FilesConnector
from kblint.models import CATEGORIES
from kblint.pipeline import run_check


def test_generation_is_deterministic_and_matches_committed(tmp_path):
    generate_goldset.write_all(tmp_path)
    committed = ROOT / "eval"
    generated_files = sorted(p.relative_to(tmp_path).as_posix()
                             for p in tmp_path.rglob("*") if p.is_file())
    committed_files = sorted(
        p.relative_to(committed).as_posix()
        for sub in ("goldset", "pairs")
        for p in (committed / sub).rglob("*") if p.is_file()
    )
    assert generated_files == committed_files
    for rel in generated_files:
        assert (tmp_path / rel).read_bytes() == (committed / rel).read_bytes(), rel


def test_dirty_has_at_least_ten_defects_per_category():
    data = goldset_lib.build_dataset("dirty")
    defects = json.loads(data["defects.json"])
    counts = {cat: 0 for cat in CATEGORIES}
    for d in defects["defects"]:
        counts[d["category"]] += 1
    for d in defects["splitter_defects"]:
        counts[d["category"]] += 1
    for cat in CATEGORIES:
        assert counts[cat] >= 10, f"{cat} 只有 {counts[cat]} 个缺陷"


def test_dirty_chunk_defects_reference_existing_chunks():
    data = goldset_lib.build_dataset("dirty")
    defects = json.loads(data["defects.json"])
    chunk_ids = {
        json.loads(line)["id"]
        for line in data["chunks.jsonl"].splitlines() if line.strip()
    }
    chunk_defects = [d for d in defects["defects"] if d.get("chunk_id")]
    assert chunk_defects
    assert all(d["chunk_id"] in chunk_ids for d in chunk_defects)
    assert any(d["rule_ids"] == ["KB-CHK-001"] for d in chunk_defects)
    assert any(d["rule_ids"] == ["KB-CHK-002"] for d in chunk_defects)
    assert any(d["rule_ids"] == ["KB-CHK-004"] for d in chunk_defects)
    assert {d["rule_ids"][0] for d in defects["splitter_defects"]} >= {
        "KB-CHK-001", "KB-CHK-002", "KB-CHK-004",
    }


def test_clean_dataset_produces_zero_issues(tmp_path):
    data = goldset_lib.build_dataset("clean")
    for rel, text in data.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    docs = FilesConnector(tmp_path / "docs").fetch()
    report = run_check(docs, goldset_lib.EVAL_CONFIG, None, "eval:clean",
                       now=goldset_lib.EVAL_TODAY)
    assert report.issues == []
    assert report.score == 100
    defects = json.loads(data["defects.json"])
    assert defects["defects"] == [] and defects["splitter_defects"] == []


def test_pairs_distribution():
    pairs = goldset_lib.build_pairs()
    assert len(pairs) >= 120
    assert len({p["id"] for p in pairs}) == len(pairs)
    conflict_kind = [p for p in pairs if p["kind"] == "conflict"]
    paraphrase_kind = [p for p in pairs if p["kind"] == "paraphrase"]
    assert len(conflict_kind) == 60 and len(paraphrase_kind) == 60
    for group in (conflict_kind, paraphrase_kind):
        labels = [p["label"] for p in group]
        assert labels.count("conflict") == 30 and labels.count("consistent") == 30
    assert all(p["a_text"].strip() and p["b_text"].strip() for p in pairs)
