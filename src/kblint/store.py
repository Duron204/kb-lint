"""运行存储层：SQLite 索引 + 每次运行的报告文件。

- 索引库位于 ``<home>/kblint.db``，表 ``runs`` 记录每次运行的状态与摘要。
- 报告文件位于 ``<home>/runs/<run_id>/``：``report.json``、``report.html``、
  ``fix-queue.md``。
- 每次操作使用独立的 SQLite 连接（后台线程写、请求线程读），不缓存连接。
- 构造时不创建目录；首次写库/写报告时按需创建。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from kblint.models import Report
from kblint.report import render_fix_queue, render_html, to_json

RUN_ID_RE = re.compile(r"^[0-9a-f]{12}$")
DEFAULT_DB_FILENAME = "kblint.db"
RUNS_DIRNAME = "runs"
INTERRUPTED_RUN_MESSAGE = "服务重启，体检已中断，请重新提交"

_CREATE_RUNS_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    source_label TEXT NOT NULL,
    judge_model TEXT,
    score INTEGER,
    confirmed INTEGER,
    unverified INTEGER,
    gate_passed INTEGER,
    gate_reasons TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    progress TEXT NOT NULL DEFAULT '[]'
)
"""


def kblint_home() -> Path:
    """返回运行数据根目录：KBLINT_HOME 非空时优先，否则 ``~/.kblint``。"""
    configured = os.environ.get("KBLINT_HOME")
    if configured:
        return Path(configured)
    return Path.home() / ".kblint"


class RunRecord(BaseModel):
    """一次运行的索引记录（不含报告正文）。"""

    id: str
    created_at: str
    finished_at: str | None = None
    status: Literal["running", "done", "failed"] = "running"
    source_label: str
    judge_model: str | None = None
    score: int | None = None
    confirmed: int | None = None
    unverified: int | None = None
    gate_passed: bool | None = None
    gate_reasons: list[str] = Field(default_factory=list)
    error: str | None = None
    progress: list[str] = Field(default_factory=list)


def _is_valid_run_id(run_id: str) -> bool:
    return isinstance(run_id, str) and RUN_ID_RE.fullmatch(run_id) is not None


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _ensure_schema(conn: sqlite3.Connection) -> None:
    """建表并补齐旧版本数据库缺失的列（如 gate_reasons）。"""
    conn.execute(_CREATE_RUNS_SQL)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(runs)")}
    if "gate_reasons" not in columns:
        conn.execute(
            "ALTER TABLE runs ADD COLUMN gate_reasons TEXT NOT NULL DEFAULT '[]'"
        )
    conn.commit()


def _row_to_record(row: sqlite3.Row) -> RunRecord:
    gate_passed = row["gate_passed"]
    keys = set(row.keys())
    return RunRecord(
        id=row["id"],
        created_at=row["created_at"],
        finished_at=row["finished_at"],
        status=row["status"],
        source_label=row["source_label"],
        judge_model=row["judge_model"],
        score=row["score"],
        confirmed=row["confirmed"],
        unverified=row["unverified"],
        gate_passed=None if gate_passed is None else bool(gate_passed),
        gate_reasons=json.loads(row["gate_reasons"]) if "gate_reasons" in keys else [],
        error=row["error"],
        progress=json.loads(row["progress"]),
    )


class RunStore:
    """运行记录存储：SQLite 只做索引，报告文件按 run_id 落盘。"""

    def __init__(self, home: Path | None = None) -> None:
        self._home = Path(home) if home is not None else kblint_home()

    @property
    def home(self) -> Path:
        return self._home

    @property
    def db_path(self) -> Path:
        return self._home / DEFAULT_DB_FILENAME

    def _connect(self) -> sqlite3.Connection:
        """打开独立连接并确保索引表存在（写库前调用）。"""
        self._home.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        _ensure_schema(conn)
        return conn

    def _connect_existing(self) -> sqlite3.Connection | None:
        """连接已有索引库；库尚未创建或尚无 ``runs`` 表时返回 None。

        库文件存在但表还未建好时（首次创建的竞态或遗留的 0 字节文件）视为
        「无数据」，让读路径与空操作路径安全返回而不是抛 ``no such table``。
        """
        if not self.db_path.is_file():
            return None
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'runs'"
        ).fetchone()
        if has_table is None:
            conn.close()
            return None
        _ensure_schema(conn)
        return conn

    def run_dir(self, run_id: str) -> Path:
        """返回某次运行的报告目录；run_id 不合法时抛 ValueError。"""
        if not _is_valid_run_id(run_id):
            raise ValueError(f"非法 run_id：{run_id}")
        return self._home / RUNS_DIRNAME / run_id

    def create_run(
        self,
        *,
        source_label: str,
        judge_model: str | None,
        run_id: str | None = None,
        created_at: str | None = None,
    ) -> RunRecord:
        """新建一条 running 状态的运行记录并返回。"""
        if run_id is None:
            run_id = uuid4().hex[:12]
        if not _is_valid_run_id(run_id):
            raise ValueError(f"非法 run_id：{run_id}")
        if created_at is None:
            created_at = _now_iso()
        record = RunRecord(
            id=run_id,
            created_at=created_at,
            source_label=source_label,
            judge_model=judge_model,
        )
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO runs (id, created_at, status, source_label, judge_model, progress)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    record.id,
                    record.created_at,
                    record.status,
                    record.source_label,
                    record.judge_model,
                    "[]",
                ),
            )
            conn.commit()
        return record

    def get_run(self, run_id: str) -> RunRecord | None:
        """按 id 取运行记录；非法 id 或不存在返回 None。"""
        if not _is_valid_run_id(run_id):
            return None
        conn = self._connect_existing()
        if conn is None:
            return None
        with closing(conn):
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return _row_to_record(row) if row is not None else None

    def list_runs(self) -> list[RunRecord]:
        """列出全部运行记录，按创建时间倒序、同时间按写入顺序倒序。"""
        conn = self._connect_existing()
        if conn is None:
            return []
        with closing(conn):
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [_row_to_record(row) for row in rows]

    def append_progress(self, run_id: str, message: str) -> None:
        """把进度消息追加到该运行记录的 progress 数组；行不存在则忽略。

        连续的“判官复核 x/y”消息会合并为最后一条，避免上百条候选刷屏。
        """
        if not _is_valid_run_id(run_id):
            return
        conn = self._connect_existing()
        if conn is None:
            return
        with closing(conn):
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT progress FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                conn.rollback()
                return
            progress = json.loads(row["progress"])
            if (
                message.startswith("判官复核 ")
                and progress
                and progress[-1].startswith("判官复核 ")
            ):
                progress[-1] = message
            else:
                progress.append(message)
            conn.execute(
                "UPDATE runs SET progress = ? WHERE id = ?",
                (json.dumps(progress, ensure_ascii=False), run_id),
            )
            conn.commit()

    def save_report_files(self, run_id: str, report: Report) -> None:
        """在运行目录下写出 report.json / report.html / fix-queue.md（UTF-8）。"""
        directory = self.run_dir(run_id)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "report.json").write_text(to_json(report), encoding="utf-8")
        (directory / "report.html").write_text(render_html(report), encoding="utf-8")
        (directory / "fix-queue.md").write_text(render_fix_queue(report), encoding="utf-8")

    def mark_finished(
        self,
        run_id: str,
        status: Literal["done", "failed"],
        *,
        score: int | None = None,
        confirmed: int | None = None,
        unverified: int | None = None,
        gate_passed: bool | None = None,
        gate_reasons: list[str] | None = None,
        error: str | None = None,
        finished_at: str | None = None,
    ) -> None:
        """把运行标记为结束并写入摘要字段（行不存在则忽略）。"""
        if not _is_valid_run_id(run_id):
            return
        conn = self._connect_existing()
        if conn is None:
            return
        if finished_at is None:
            finished_at = _now_iso()
        gate_value = None if gate_passed is None else int(gate_passed)
        reasons_json = json.dumps(gate_reasons or [], ensure_ascii=False)
        with closing(conn):
            conn.execute(
                "UPDATE runs SET status = ?, finished_at = ?, score = ?, confirmed = ?,"
                " unverified = ?, gate_passed = ?, gate_reasons = ?, error = ? WHERE id = ?",
                (
                    status,
                    finished_at,
                    score,
                    confirmed,
                    unverified,
                    gate_value,
                    reasons_json,
                    error,
                    run_id,
                ),
            )
            conn.commit()

    def delete_run(self, run_id: str) -> bool:
        """删除运行记录及其报告目录；记录不存在返回 False。"""
        if not _is_valid_run_id(run_id):
            return False
        deleted = False
        conn = self._connect_existing()
        if conn is not None:
            with closing(conn):
                cursor = conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
                conn.commit()
                deleted = cursor.rowcount > 0
        shutil.rmtree(self.run_dir(run_id), ignore_errors=True)
        return deleted

    def fail_interrupted_runs(
        self,
        *,
        error: str = INTERRUPTED_RUN_MESSAGE,
        finished_at: str | None = None,
    ) -> list[str]:
        """把遗留的 running 记录标记为 failed（服务启动时回收中断任务）。

        容器重启或进程崩溃时，线程中的在途任务不会走完；启动时调用本方法，
        避免记录永久停在 running、无法删除并触发前端无限轮询。返回被回收的
        run_id 列表（无数据库或无记录时返回空列表）。
        """
        conn = self._connect_existing()
        if conn is None:
            return []
        if finished_at is None:
            finished_at = _now_iso()
        with closing(conn):
            rows = conn.execute(
                "SELECT id FROM runs WHERE status = 'running' ORDER BY created_at, rowid"
            ).fetchall()
            if not rows:
                return []
            run_ids = [row["id"] for row in rows]
            conn.execute(
                "UPDATE runs SET status = 'failed', finished_at = ?, error = ?"
                " WHERE status = 'running'",
                (finished_at, error),
            )
            conn.commit()
        return run_ids
