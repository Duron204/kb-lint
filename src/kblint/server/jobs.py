"""后台体检任务编排：判官构建、同步执行与守护线程任务队列管理。"""

from __future__ import annotations

import contextlib
import os
import queue
import threading
from collections.abc import Callable
from pathlib import Path

from kblint.config import ConfigError, KblintConfig, Thresholds
from kblint.connectors import ConnectorError, SourceConnector
from kblint.gate import gate_failure_reasons, judge_all_failed
from kblint.judge import Judge, JudgeUnavailableError, OllamaJudge
from kblint.judge.cache import Cache
from kblint.pipeline import run_check
from kblint.server.schemas import JudgePayload
from kblint.store import RunRecord, RunStore

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
JUDGE_ALL_FAILED_MESSAGE = "判官调用全部失败，无法给出可信结果"
SHUTDOWN_CANCELLED_MESSAGE = "服务关闭，体检已取消"

# 工作项：(run_id, 执行函数)；None 为让工作线程退出的哨兵。
_WorkItem = tuple[str, Callable[[], None]]
_QueueItem = _WorkItem | None


def build_judge(payload: JudgePayload, *, home: Path, max_pairs: int) -> OllamaJudge:
    """根据请求与运行数据根目录构造 Ollama 判官（缓存位于 ``home/cache.json``）。"""
    base_url = (
        payload.base_url
        or os.environ.get("OLLAMA_BASE_URL")
        or DEFAULT_OLLAMA_BASE_URL
    )
    return OllamaJudge(
        model=payload.model,
        base_url=base_url,
        max_pairs=max_pairs,
        cache=Cache(home / "cache.json"),
    )


def execute_run(
    store: RunStore,
    run_id: str,
    *,
    connector: SourceConnector,
    judge: Judge | None,
    config: KblintConfig,
    thresholds: Thresholds,
) -> None:
    """同步执行一次完整体检并落库；任何异常都转为 failed 状态，绝不向外抛出。"""
    try:
        store.append_progress(run_id, "拉取知识库")
        documents = connector.fetch()
        report = run_check(
            documents,
            config,
            judge,
            source_label=connector.label,
            progress=lambda message: store.append_progress(run_id, message),
        )
        gate_reasons = gate_failure_reasons(report, thresholds)
        report = report.model_copy(
            update={"gate_passed": not gate_reasons, "gate_reasons": gate_reasons}
        )
        store.append_progress(run_id, "生成报告")
        store.save_report_files(run_id, report)
        if judge_all_failed(report):
            store.mark_finished(
                run_id,
                "failed",
                score=report.score,
                confirmed=report.stats.confirmed,
                unverified=report.stats.unverified,
                error=JUDGE_ALL_FAILED_MESSAGE,
            )
        else:
            store.mark_finished(
                run_id,
                "done",
                score=report.score,
                confirmed=report.stats.confirmed,
                unverified=report.stats.unverified,
                gate_passed=not gate_reasons,
                gate_reasons=gate_reasons,
            )
    except (ConfigError, ConnectorError, JudgeUnavailableError) as exc:
        store.mark_finished(run_id, "failed", error=str(exc))
    except Exception as exc:  # noqa: BLE001 - 后台任务线程必须兜底，不得让服务崩溃
        store.mark_finished(run_id, "failed", error=f"内部错误：{type(exc).__name__}: {exc}")


class JobManager:
    """体检任务执行器：默认用守护线程 + 队列后台执行，``sync=True`` 时在调用线程同步执行。

    不使用 ``ThreadPoolExecutor``：其工作线程是非守护线程，解释器退出时会等待
    在途任务跑完，导致 Ctrl+C 后 ``kblint serve`` 迟迟无法退出。这里自管守护线程，
    构造时无任何副作用，首次 ``submit`` 才按需启动工作线程。
    """

    def __init__(
        self, store: RunStore, *, max_workers: int = 1, sync: bool = False
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers 必须大于等于 1")
        self.store = store
        self.sync = sync
        self._max_workers = max_workers
        self._queue: queue.Queue[_QueueItem] = queue.Queue()
        self._lock = threading.Lock()
        self._closed = False
        self._shutdown_started = False
        self._workers: list[threading.Thread] = []

    def submit(
        self,
        *,
        connector: SourceConnector,
        judge: Judge | None,
        config: KblintConfig,
        thresholds: Thresholds,
    ) -> str:
        """创建运行记录并提交执行，返回 run_id；关闭后调用抛出 RuntimeError。"""
        if self.sync:
            with self._lock:
                if self._closed:
                    raise RuntimeError("任务执行器已关闭，无法提交新任务")
                record = self._create_record(connector, judge)
            execute_run(
                self.store,
                record.id,
                connector=connector,
                judge=judge,
                config=config,
                thresholds=thresholds,
            )
            return record.id

        with self._lock:
            if self._closed:
                raise RuntimeError("任务执行器已关闭，无法提交新任务")
            record = self._create_record(connector, judge)

            def _run() -> None:
                execute_run(
                    self.store,
                    record.id,
                    connector=connector,
                    judge=judge,
                    config=config,
                    thresholds=thresholds,
                )

            self._ensure_workers_locked()
            self._queue.put((record.id, _run))
        return record.id

    def _create_record(
        self, connector: SourceConnector, judge: Judge | None
    ) -> RunRecord:
        return self.store.create_run(
            source_label=connector.label,
            judge_model=judge.model if judge is not None else None,
        )

    def _ensure_workers_locked(self) -> None:
        """按需启动守护工作线程；调用方必须持有 ``self._lock``。"""
        while len(self._workers) < self._max_workers:
            worker = threading.Thread(
                target=self._worker,
                name=f"kblint-job-{len(self._workers) + 1}",
                daemon=True,
            )
            worker.start()
            self._workers.append(worker)

    def _worker(self) -> None:
        """工作线程主循环：不断取队列项执行，遇到哨兵 None 退出。"""
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                _, func = item
                # execute_run 已兜底捕获异常；这里再兜一层，保证工作线程绝不崩溃。
                with contextlib.suppress(Exception):
                    func()
            finally:
                self._queue.task_done()

    def shutdown(self, wait: bool = True) -> None:
        """关闭任务执行器。

        - ``wait=True``：标记关闭并在已排队任务之后投递退出哨兵，等待工作线程退出。
        - ``wait=False``：标记关闭后立即返回；排空尚未开始的队列项并标记为失败
          （避免记录永远停留在 running），在途任务继续在守护线程上运行，
          进程退出时随之结束。
        """
        with self._lock:
            self._closed = True
            workers = list(self._workers)
            if not self._shutdown_started:
                self._shutdown_started = True
                if not wait:
                    while True:
                        try:
                            item = self._queue.get_nowait()
                        except queue.Empty:
                            break
                        if item is None:
                            self._queue.task_done()
                            continue
                        run_id, _ = item
                        self.store.mark_finished(
                            run_id, "failed", error=SHUTDOWN_CANCELLED_MESSAGE
                        )
                        self._queue.task_done()
                for _ in workers:
                    self._queue.put(None)
        if wait:
            for worker in workers:
                worker.join()
