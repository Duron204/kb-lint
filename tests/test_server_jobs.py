"""后台任务编排测试：判官构建、``execute_run`` 各结果路径与 ``JobManager``。"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from kblint.config import KblintConfig, SourceConfig, Thresholds
from kblint.connectors import FilesConnector
from kblint.judge import JudgeUnavailableError
from kblint.server.jobs import JobManager, build_judge, execute_run
from kblint.server.schemas import JudgePayload
from kblint.store import RunStore

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

CLEAN_GUIDE = """---
title: 报销指南
source: 财务处
---

员工出差期间发生的住宿费和城市间交通费，应当在出差结束后十五个工作日内凭合规票据通过公司财务系统提交报销申请，并经直属主管审批签字后送交财务部门审核入账，逾期未提交的费用原则上不予受理。
"""

FILLERS = (
    "本条款适用于研发部门员工在成都本地出差期间的酒店费用报销。",
    "本办法由财务处负责解释，自发布之日起在华东区域各分支机构施行。",
)
CONFLICT_A_TEXT = f"住宿报销上限 800 元/晚。{FILLERS[0]}"
CONFLICT_B_TEXT = f"住宿报销上限 1500 元/晚。{FILLERS[1]}"


def _files_setup(directory: Path) -> tuple[FilesConnector, KblintConfig]:
    connector = FilesConnector(str(directory))
    config = KblintConfig(source=SourceConfig(type="files", path=str(directory)))
    return connector, config


def _clean_dir(tmp_path: Path) -> Path:
    kb = tmp_path / "kb"
    kb.mkdir()
    (kb / "guide.md").write_text(CLEAN_GUIDE, encoding="utf-8")
    return kb


class FailingReadyJudge:
    """``check_ready`` 抛出判官不可用异常的假判官，``review`` 不应被调用。"""

    model = "qwen3:4b"
    prompt_version = "v1"
    max_pairs = 10
    cache_hits = 0

    def __init__(self) -> None:
        self.review_called = False

    def check_ready(self) -> None:
        raise JudgeUnavailableError("未找到模型 qwen3:4b，请先运行 ollama pull qwen3:4b")

    def review(self, kind: str, a_text: str, b_text: str):
        self.review_called = True
        raise AssertionError("review 不应被调用")


class AllNoneJudge:
    """``check_ready`` 通过但 ``review`` 恒返回 ``None`` 的假判官。"""

    def __init__(self, *, model: str = "fake", max_pairs: int = 10) -> None:
        self.model = model
        self.prompt_version = "v2"
        self.max_pairs = max_pairs
        self.cache_hits = 0
        self.calls = 0

    def check_ready(self) -> None:
        pass

    def review(self, kind: str, a_text: str, b_text: str):
        self.calls += 1


def test_build_judge_defaults_and_cache_path(tmp_path, monkeypatch):
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)

    judge = build_judge(JudgePayload(), home=tmp_path, max_pairs=7)
    assert judge.base_url == "http://localhost:11434"
    assert judge.model == "qwen3:4b"
    assert judge.max_pairs == 7
    assert judge.cache.path == tmp_path / "cache.json"

    monkeypatch.setenv("OLLAMA_BASE_URL", "http://x:1")
    from_env = build_judge(JudgePayload(), home=tmp_path, max_pairs=7)
    assert from_env.base_url == "http://x:1"

    explicit = build_judge(JudgePayload(base_url="http://y:2"), home=tmp_path, max_pairs=7)
    assert explicit.base_url == "http://y:2"


def test_execute_run_done_files_and_metrics(tmp_path):
    store = RunStore(tmp_path / "home")
    dirty = EXAMPLES / "dirty-kb"
    connector, config = _files_setup(dirty)
    run = store.create_run(source_label=connector.label, judge_model=None)

    execute_run(
        store,
        run.id,
        connector=connector,
        judge=None,
        config=config,
        thresholds=Thresholds(fail_under=90),
    )

    record = store.get_run(run.id)
    assert record is not None
    assert record.status == "done"
    assert record.score == 0
    assert record.confirmed == 12
    assert record.unverified == 1
    assert record.gate_passed is False
    assert record.error is None

    progress = record.progress
    assert progress[0] == "拉取知识库"
    assert "确定性规则检查" in progress
    assert "候选抽取" in progress
    assert "计分组装" in progress
    assert progress[-1] == "生成报告"

    run_dir = store.run_dir(run.id)
    for filename in ("report.json", "report.html", "fix-queue.md"):
        assert (run_dir / filename).is_file()


def test_execute_run_gate_passed_with_clean_dir(tmp_path):
    store = RunStore(tmp_path / "home")
    connector, config = _files_setup(_clean_dir(tmp_path))
    run = store.create_run(source_label=connector.label, judge_model=None)

    execute_run(
        store,
        run.id,
        connector=connector,
        judge=None,
        config=config,
        thresholds=Thresholds(),
    )

    record = store.get_run(run.id)
    assert record is not None
    assert record.status == "done"
    assert record.gate_passed is True
    assert record.score == 100
    assert record.confirmed == 0
    assert record.error is None

    saved = json.loads((store.run_dir(run.id) / "report.json").read_text(encoding="utf-8"))
    assert saved["gate_passed"] is True
    assert saved["gate_reasons"] == []
    fix_queue = (store.run_dir(run.id) / "fix-queue.md").read_text(encoding="utf-8")
    assert "> 门禁：通过" in fix_queue


def test_execute_run_judge_unavailable_marks_failed(tmp_path):
    store = RunStore(tmp_path / "home")
    connector, config = _files_setup(_clean_dir(tmp_path))
    run = store.create_run(source_label=connector.label, judge_model="qwen3:4b")
    judge = FailingReadyJudge()

    execute_run(
        store,
        run.id,
        connector=connector,
        judge=judge,
        config=config,
        thresholds=Thresholds(),
    )

    record = store.get_run(run.id)
    assert record is not None
    assert record.status == "failed"
    assert record.error is not None
    assert "ollama pull qwen3:4b" in record.error
    assert not (store.run_dir(run.id) / "report.json").exists()
    assert judge.review_called is False


def test_execute_run_judge_all_failed_writes_report_then_failed(tmp_path):
    kb = tmp_path / "kb"
    kb.mkdir()
    (kb / "travel-a.md").write_text(
        f"---\ntitle: 差旅报销制度（2024）\nsource: 财务处\n---\n\n{CONFLICT_A_TEXT}\n",
        encoding="utf-8",
    )
    (kb / "travel-b.md").write_text(
        f"---\ntitle: 差旅报销制度（2025）\nsource: 财务处\n---\n\n{CONFLICT_B_TEXT}\n",
        encoding="utf-8",
    )

    store = RunStore(tmp_path / "home")
    connector, config = _files_setup(kb)
    run = store.create_run(source_label=connector.label, judge_model="fake")
    judge = AllNoneJudge(max_pairs=10)

    execute_run(
        store,
        run.id,
        connector=connector,
        judge=judge,
        config=config,
        thresholds=Thresholds(),
    )

    record = store.get_run(run.id)
    assert record is not None
    assert record.status == "failed"
    assert record.error == "判官调用全部失败，无法给出可信结果"
    assert judge.calls > 0
    assert record.score is not None

    report_path = store.run_dir(run.id) / "report.json"
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["score"] == record.score


def test_execute_run_unexpected_exception_marks_failed_without_raise(tmp_path, monkeypatch):
    store = RunStore(tmp_path / "home")
    connector, config = _files_setup(_clean_dir(tmp_path))
    run = store.create_run(source_label=connector.label, judge_model=None)

    def _boom() -> list:
        raise RuntimeError("boom")

    monkeypatch.setattr(connector, "fetch", _boom)

    execute_run(
        store,
        run.id,
        connector=connector,
        judge=None,
        config=config,
        thresholds=Thresholds(),
    )

    record = store.get_run(run.id)
    assert record is not None
    assert record.status == "failed"
    assert record.error is not None
    assert record.error.startswith("内部错误：RuntimeError")
    assert not (store.run_dir(run.id) / "report.json").exists()


def test_job_manager_background_completes(tmp_path):
    store = RunStore(tmp_path / "home")
    connector, config = _files_setup(EXAMPLES / "dirty-kb")
    manager = JobManager(store)

    try:
        run_id = manager.submit(
            connector=connector,
            judge=None,
            config=config,
            thresholds=Thresholds(),
        )
        deadline = time.monotonic() + 5.0
        record = store.get_run(run_id)
        while record is not None and record.status == "running" and time.monotonic() < deadline:
            time.sleep(0.02)
            record = store.get_run(run_id)
    finally:
        manager.shutdown(wait=True)

    assert record is not None
    assert record.status == "done"
    assert record.source_label == connector.label
    assert record.judge_model is None


def test_job_manager_sync_mode_runs_inline(tmp_path):
    store = RunStore(tmp_path / "home")
    connector, config = _files_setup(_clean_dir(tmp_path))
    manager = JobManager(store, sync=True)
    try:
        run_id = manager.submit(
            connector=connector,
            judge=None,
            config=config,
            thresholds=Thresholds(),
        )
        record = store.get_run(run_id)
    finally:
        manager.shutdown(wait=True)

    assert record is not None
    assert record.status == "done"
    assert record.score == 100


class BlockingConnector:
    """包装真实连接器：``fetch`` 先置位 ``started``，再等待 ``release`` 后转发。"""

    def __init__(self, inner: FilesConnector, started: threading.Event, release: threading.Event) -> None:
        self._inner = inner
        self._started = started
        self._release = release
        self.label = f"{inner.label}:blocking"

    def fetch(self):
        self._started.set()
        self._release.wait(timeout=10.0)
        return self._inner.fetch()


def _wait_until(predicate, *, timeout: float = 5.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def test_job_manager_shutdown_cancels_queued_runs(tmp_path):
    store = RunStore(tmp_path / "home")
    inner, config = _files_setup(_clean_dir(tmp_path))
    started = threading.Event()
    release = threading.Event()
    connector = BlockingConnector(inner, started, release)
    manager = JobManager(store, max_workers=1)

    try:
        run_a = manager.submit(
            connector=connector,
            judge=None,
            config=config,
            thresholds=Thresholds(),
        )
        assert started.wait(timeout=5.0)

        def _a_started_fetch() -> bool:
            record = store.get_run(run_a)
            return record is not None and "拉取知识库" in record.progress

        assert _wait_until(_a_started_fetch)
        record_a = store.get_run(run_a)
        assert record_a is not None and record_a.status == "running"

        run_b = manager.submit(
            connector=inner,
            judge=None,
            config=config,
            thresholds=Thresholds(),
        )

        begin = time.monotonic()
        manager.shutdown(wait=False)
        elapsed = time.monotonic() - begin
        assert elapsed < 1.0

        record_b = store.get_run(run_b)
        assert record_b is not None
        assert record_b.status == "failed"
        assert record_b.error is not None and "取消" in record_b.error

        release.set()

        def _a_done() -> bool:
            record = store.get_run(run_a)
            return record is not None and record.status != "running"

        assert _wait_until(_a_done, timeout=5.0)
        record_a = store.get_run(run_a)
        assert record_a is not None
        assert record_a.status == "done"
    finally:
        release.set()
        manager.shutdown(wait=True)


def test_job_manager_concurrent_runs_max_workers_2(tmp_path):
    store = RunStore(tmp_path / "home")
    connector_a, config_a = _files_setup(EXAMPLES / "dirty-kb")
    connector_b, config_b = _files_setup(EXAMPLES / "dirty-kb-chunks")
    manager = JobManager(store, max_workers=2)

    try:
        run_a = manager.submit(
            connector=connector_a,
            judge=None,
            config=config_a,
            thresholds=Thresholds(),
        )
        run_b = manager.submit(
            connector=connector_b,
            judge=None,
            config=config_b,
            thresholds=Thresholds(),
        )

        def _all_finished() -> bool:
            records = [store.get_run(run_a), store.get_run(run_b)]
            return all(record is not None and record.status != "running" for record in records)

        assert _wait_until(_all_finished, timeout=10.0, interval=0.05)
    finally:
        manager.shutdown(wait=True)

    assert run_a != run_b
    dir_a = store.run_dir(run_a)
    dir_b = store.run_dir(run_b)
    assert dir_a != dir_b
    for run_id in (run_a, run_b):
        record = store.get_run(run_id)
        assert record is not None
        assert record.status == "done"
        assert (store.run_dir(run_id) / "report.json").is_file()
