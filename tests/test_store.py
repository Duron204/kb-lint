"""运行存储层测试：SQLite 索引 + 每次运行的报告文件。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kblint.models import JudgeMeta, Report, RunStats
from kblint.report import render_fix_queue, render_html, to_json
from kblint.store import (
    DEFAULT_DB_FILENAME,
    INTERRUPTED_RUN_MESSAGE,
    RUN_ID_RE,
    RUNS_DIRNAME,
    RunRecord,
    RunStore,
    kblint_home,
)


def make_report() -> Report:
    return Report(
        tool_version="0.1.0",
        source_label="files:docs",
        created_at="2026-12-22T10:00:00+00:00",
        score=88,
        stats=RunStats(documents=1, chunks=2),
        judge_meta=JudgeMeta(),
    )


def test_kblint_home_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("KBLINT_HOME", str(tmp_path / "kh"))
    assert kblint_home() == tmp_path / "kh"


def test_kblint_home_empty_env_falls_back_to_user_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KBLINT_HOME", "")
    assert kblint_home() == Path.home() / ".kblint"


def test_constructor_does_not_create_home(tmp_path: Path) -> None:
    home = tmp_path / "home"
    store = RunStore(home)
    assert store.home == home
    assert store.db_path == home / DEFAULT_DB_FILENAME
    assert store.get_run("aaaaaaaaaaaa") is None
    assert store.list_runs() == []
    assert not home.exists()


def test_empty_db_file_is_tolerated_by_read_and_noop_paths(tmp_path: Path) -> None:
    home = tmp_path / "home"
    db_path = home / DEFAULT_DB_FILENAME
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.write_bytes(b"")

    store = RunStore(home)
    assert store.get_run("aaaaaaaaaaaa") is None
    assert store.list_runs() == []
    store.append_progress("aaaaaaaaaaaa", "x")
    store.mark_finished("aaaaaaaaaaaa", "failed")
    assert store.delete_run("aaaaaaaaaaaa") is False


def test_create_get_list_and_persist(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    assert store.db_path == tmp_path / DEFAULT_DB_FILENAME
    r1 = store.create_run(
        source_label="files:docs",
        judge_model=None,
        run_id="aaaaaaaaaaaa",
        created_at="2026-12-22T10:00:00+00:00",
    )
    r2 = store.create_run(
        source_label="dify:ds",
        judge_model="qwen3:4b",
        run_id="bbbbbbbbbbbb",
        created_at="2026-12-22T11:00:00+00:00",
    )
    assert isinstance(r1, RunRecord)
    assert r1.id == "aaaaaaaaaaaa" and r1.created_at == "2026-12-22T10:00:00+00:00"
    assert r1.source_label == "files:docs" and r1.judge_model is None
    assert r1.finished_at is None and r1.score is None and r1.confirmed is None
    assert r1.unverified is None and r1.gate_passed is None and r1.error is None
    assert r1.status == "running" and r1.progress == [] and r2.judge_model == "qwen3:4b"
    store.append_progress("aaaaaaaaaaaa", "确定性规则检查")
    store.mark_finished("aaaaaaaaaaaa", "done", score=88, confirmed=3, unverified=1, gate_passed=True)
    other = RunStore(tmp_path)  # 新实例读同一个 SQLite
    got = other.get_run("aaaaaaaaaaaa")
    assert got is not None and got.status == "done" and got.score == 88
    assert got.gate_passed is True and got.confirmed == 3 and got.unverified == 1
    assert got.progress == ["确定性规则检查"] and got.finished_at is not None
    assert [r.id for r in other.list_runs()] == ["bbbbbbbbbbbb", "aaaaaaaaaaaa"]


def test_list_runs_same_created_at_puts_latest_insert_first(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    store.create_run(
        source_label="files:a",
        judge_model=None,
        run_id="aaaaaaaaaaaa",
        created_at="2026-12-22T10:00:00+00:00",
    )
    store.create_run(
        source_label="files:b",
        judge_model=None,
        run_id="bbbbbbbbbbbb",
        created_at="2026-12-22T10:00:00+00:00",
    )
    assert [r.id for r in store.list_runs()] == ["bbbbbbbbbbbb", "aaaaaaaaaaaa"]


def test_append_progress_appends_in_order(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = store.create_run(source_label="files:x", judge_model=None)
    store.append_progress(run.id, "确定性规则检查")
    store.append_progress(run.id, "判官复核")
    got = store.get_run(run.id)
    assert got is not None
    assert got.progress == ["确定性规则检查", "判官复核"]


def test_unknown_and_malformed_ids(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    assert store.get_run("cccccccccccc") is None
    assert store.get_run("../etc") is None
    assert store.get_run("AAAAAAAAAAAA") is None
    assert store.delete_run("cccccccccccc") is False
    assert store.delete_run("../etc") is False
    with pytest.raises(ValueError, match="非法 run_id"):
        store.run_dir("../x")
    assert store.run_dir("aaaaaaaaaaaa") == tmp_path / RUNS_DIRNAME / "aaaaaaaaaaaa"


def test_save_report_files_and_delete(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = store.create_run(source_label="files:x", judge_model=None)
    report = make_report()
    store.save_report_files(run.id, report)
    d = store.run_dir(run.id)
    assert d == tmp_path / RUNS_DIRNAME / run.id
    assert (d / "report.json").is_file() and (d / "report.html").is_file() and (d / "fix-queue.md").is_file()
    assert json.loads((d / "report.json").read_text(encoding="utf-8"))["score"] == report.score
    assert (d / "report.json").read_text(encoding="utf-8") == to_json(report)
    assert (d / "report.html").read_text(encoding="utf-8") == render_html(report)
    assert (d / "fix-queue.md").read_text(encoding="utf-8") == render_fix_queue(report)
    assert store.delete_run(run.id) is True
    assert store.get_run(run.id) is None and not d.exists()


def test_mark_finished_failed_defaults(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = store.create_run(source_label="files:x", judge_model=None)
    store.mark_finished(run.id, "failed", error="boom")
    got = store.get_run(run.id)
    assert got is not None
    assert got.status == "failed" and got.error == "boom"
    assert got.gate_passed is None and got.finished_at is not None
    assert got.score is None and got.confirmed is None and got.unverified is None


def test_mark_finished_gate_passed_false_roundtrip(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = store.create_run(source_label="files:x", judge_model=None)
    store.mark_finished(
        run.id,
        "done",
        score=100,
        gate_passed=False,
        finished_at="2026-12-22T12:00:00+00:00",
    )
    got = store.get_run(run.id)
    assert got is not None
    assert got.gate_passed is False
    assert got.finished_at == "2026-12-22T12:00:00+00:00"


def test_delete_while_running_only_removes_row_and_dir(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    target = store.create_run(source_label="files:x", judge_model=None, run_id="aaaaaaaaaaaa")
    keep = store.create_run(source_label="files:y", judge_model=None, run_id="bbbbbbbbbbbb")
    store.save_report_files(target.id, make_report())
    store.save_report_files(keep.id, make_report())
    target_dir = store.run_dir(target.id)
    keep_dir = store.run_dir(keep.id)
    assert target_dir.is_dir() and keep_dir.is_dir()
    assert store.delete_run(target.id) is True
    assert store.get_run(target.id) is None and not target_dir.exists()
    assert store.get_run(keep.id) is not None and keep_dir.is_dir()


def test_append_progress_unknown_run_is_noop(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    store.append_progress("cccccccccccc", "不应报错")
    assert store.get_run("cccccccccccc") is None


def test_default_run_id_and_created_at(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = store.create_run(source_label="files:x", judge_model=None)
    assert RUN_ID_RE.match(run.id)
    assert len(run.id) == 12
    assert run.created_at.startswith("20") and "T" in run.created_at
    assert run.created_at.endswith("+00:00")
    got = store.get_run(run.id)
    assert got is not None and got.id == run.id


def test_fail_interrupted_runs_marks_only_running(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    running = store.create_run(
        source_label="files:running",
        judge_model=None,
        run_id="aaaaaaaaaaaa",
        created_at="2026-12-22T10:00:00+00:00",
    )
    done = store.create_run(
        source_label="files:done",
        judge_model=None,
        run_id="bbbbbbbbbbbb",
        created_at="2026-12-22T11:00:00+00:00",
    )
    store.mark_finished(done.id, "done", score=88, gate_passed=True)

    reclaimed = store.fail_interrupted_runs(finished_at="2026-12-22T12:00:00+00:00")
    assert reclaimed == [running.id]

    got = store.get_run(running.id)
    assert got is not None
    assert got.status == "failed"
    assert got.error == INTERRUPTED_RUN_MESSAGE
    assert got.finished_at == "2026-12-22T12:00:00+00:00"

    untouched = store.get_run(done.id)
    assert untouched is not None and untouched.status == "done" and untouched.score == 88
    assert store.fail_interrupted_runs() == []


def test_fail_interrupted_runs_without_db_is_noop(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "missing-home")
    assert store.fail_interrupted_runs() == []
    assert not (tmp_path / "missing-home").exists()
