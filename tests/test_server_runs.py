"""runs API 测试：创建、列表、详情、导出与删除。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from kblint.judge import JudgeResult, JudgeUnavailableError
from kblint.server.app import create_app
from kblint.server.jobs import JobManager
from kblint.store import RUN_ID_RE, RunStore

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

CLEAN_GUIDE = """---
title: 报销指南
source: 财务处
---

员工出差期间发生的住宿费和城市间交通费，应当在出差结束后十五个工作日内凭合规票据通过公司财务系统提交报销申请，并经直属主管审批签字后送交财务部门审核入账，逾期未提交的费用原则上不予受理。
"""


@pytest.fixture
def store(tmp_path):
    return RunStore(tmp_path / "home")


@pytest.fixture
def job_manager(store):
    manager = JobManager(store, sync=True)
    yield manager
    manager.shutdown(wait=True)


@pytest.fixture
def client(tmp_path, store, job_manager):
    app = create_app(
        static_dir=tmp_path / "static",
        allowed_roots=[EXAMPLES],
        store=store,
        job_manager=job_manager,
    )
    return TestClient(app)


def _post_dirty(client: TestClient) -> str:
    resp = client.post(
        "/api/runs",
        json={
            "source": {"type": "files", "path": str(EXAMPLES / "dirty-kb")},
            "thresholds": {"fail_under": 90},
        },
    )
    assert resp.status_code == 202
    return resp.json()["run_id"]


def _write_clean_kb(tmp_path: Path) -> Path:
    kb = tmp_path / "clean-kb"
    kb.mkdir()
    (kb / "guide.md").write_text(CLEAN_GUIDE, encoding="utf-8")
    return kb


def test_create_run_dirty_example_end_to_end(client):
    resp = client.post(
        "/api/runs",
        json={
            "source": {"type": "files", "path": str(EXAMPLES / "dirty-kb")},
            "thresholds": {"fail_under": 90},
        },
    )
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]
    assert RUN_ID_RE.fullmatch(run_id)

    detail = client.get(f"/api/runs/{run_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["id"] == run_id
    assert data["status"] == "done"
    assert data["judge_model"] is None
    assert data["score"] < 100
    assert data["confirmed"] >= 1
    assert data["unverified"] >= 1
    assert data["gate_passed"] is False
    assert data["source_label"] == f"files:{(EXAMPLES / 'dirty-kb').resolve()}"
    assert data["report"] is not None
    assert data["report"]["score"] == data["score"]
    assert data["report"]["schema_version"] == "1"
    assert data["progress"][0] == "拉取知识库"

    listed = client.get("/api/runs")
    assert listed.status_code == 200
    runs = listed.json()["runs"]
    assert runs[0]["id"] == run_id
    assert "progress" not in runs[0]


def test_export_formats_and_delete(client, store):
    run_id = _post_dirty(client)
    detail = client.get(f"/api/runs/{run_id}").json()

    resp = client.get(f"/api/runs/{run_id}/export?format=json")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.headers["content-disposition"] == 'attachment; filename="report.json"'
    assert json.loads(resp.content)["score"] == detail["score"]

    resp = client.get(f"/api/runs/{run_id}/export?format=html")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert resp.headers["content-disposition"] == 'attachment; filename="report.html"'
    assert "<style" in resp.text

    resp = client.get(f"/api/runs/{run_id}/export?format=md")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/markdown")
    assert resp.headers["content-disposition"] == 'attachment; filename="fix-queue.md"'
    assert resp.text.startswith("# 修复队列")

    resp = client.get(f"/api/runs/{run_id}/export?format=xml")
    assert resp.status_code == 422

    resp = client.get("/api/runs/abcdabcdabcd/export?format=json")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/json")

    resp = client.delete(f"/api/runs/{run_id}")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True}

    assert client.get(f"/api/runs/{run_id}").status_code == 404
    assert client.delete(f"/api/runs/{run_id}").status_code == 404
    assert not store.run_dir(run_id).exists()


def test_two_runs_get_distinct_ids_and_dirs(client, store):
    first_dir = EXAMPLES / "dirty-kb"
    second_dir = EXAMPLES / "dirty-kb-chunks"
    contents = []

    for directory in (first_dir, second_dir):
        resp = client.post(
            "/api/runs",
            json={"source": {"type": "files", "path": str(directory)}},
        )
        assert resp.status_code == 202
        contents.append((resp.json()["run_id"], directory))

    first_id, _ = contents[0]
    second_id, _ = contents[1]
    assert first_id != second_id

    for run_id, directory in contents:
        report_path = store.run_dir(run_id) / "report.json"
        assert report_path.is_file()
        report = json.loads(report_path.read_text(encoding="utf-8"))
        record = store.get_run(run_id)
        assert record is not None
        assert report["source_label"] == f"files:{directory.resolve()}"
        assert record.source_label == report["source_label"]


def test_post_validation_errors_return_400(client, tmp_path, monkeypatch):
    monkeypatch.delenv("DIFY_API_KEY", raising=False)
    outside = tmp_path / "outside"
    outside.mkdir()

    cases = [
        {"source": {"type": "files", "path": str(outside)}},
        {"source": {"type": "files", "path": str(EXAMPLES / "no-such-dir")}},
        {"source": {"type": "dify", "base_url": "http://dify.test/v1"}},
        {"source": {"type": "dify", "dataset_id": "ds"}},
        {"source": {"type": "qdrant", "collection": "c"}},
        {"source": {"type": "qdrant", "url": "http://q"}},
        {
            "source": {"type": "files", "path": str(EXAMPLES / "dirty-kb")},
            "thresholds": {"fail_on": "bogus"},
        },
    ]
    for body in cases:
        resp = client.post("/api/runs", json=body)
        assert resp.status_code == 400, body
        detail = resp.json()["detail"]
        assert isinstance(detail, str) and detail
        assert any("\u4e00" <= ch <= "\u9fff" for ch in detail), detail

    resp = client.post("/api/runs", json={})
    assert resp.status_code == 422

    resp = client.post("/api/runs", json={"source": {"type": "unknown"}})
    assert resp.status_code == 422

    assert client.get("/api/runs").json()["runs"] == []


def test_api_key_never_persisted_or_echoed(client, store):
    body = {
        "source": {
            "type": "dify",
            "base_url": "http://dify.test/v1",
            "dataset_id": "ds",
            "api_key": "s3cret-key",
        }
    }

    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(
            return_value=httpx.Response(
                401, json={"code": "unauthorized", "message": "Access token is invalid"}
            )
        )
        resp = client.post("/api/runs", json=body)

    assert resp.status_code == 202
    run_id = resp.json()["run_id"]

    detail = client.get(f"/api/runs/{run_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["status"] == "failed"
    assert data["error"]
    assert data["report"] is None

    assert "s3cret-key" not in detail.text
    assert "s3cret-key" not in client.get("/api/runs").text
    assert b"s3cret-key" not in (store.home / "kblint.db").read_bytes()
    run_dir = store.run_dir(run_id)
    if run_dir.exists():
        for path in run_dir.rglob("*"):
            if path.is_file():
                assert b"s3cret-key" not in path.read_bytes()

    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(
            return_value=httpx.Response(
                401, json={"code": "unauthorized", "message": "Access token is invalid"}
            )
        )
        test_resp = client.post("/api/sources/test", json=body["source"])

    assert test_resp.status_code == 200
    assert test_resp.json()["ok"] is False
    assert "s3cret-key" not in test_resp.text


def test_delete_running_returns_409_and_export_missing_report_404(client, store):
    run = store.create_run(source_label="files:x", judge_model=None)

    resp = client.delete(f"/api/runs/{run.id}")
    assert resp.status_code == 409
    assert "仍在运行" in resp.json()["detail"]

    detail = client.get(f"/api/runs/{run.id}")
    assert detail.status_code == 200
    assert detail.json()["report"] is None

    resp = client.get(f"/api/runs/{run.id}/export?format=json")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["detail"]


def test_judge_payload_enables_judge(store, job_manager, tmp_path, monkeypatch):
    kb = _write_clean_kb(tmp_path)
    captured: dict = {}

    class FakeJudge:
        model = "qwen3:4b"
        prompt_version = "v1"
        cache_hits = 0

        def __init__(self, max_pairs: int) -> None:
            self.max_pairs = max_pairs

        def check_ready(self) -> None:
            pass

        def review(self, kind: str, a_text: str, b_text: str) -> JudgeResult:
            return JudgeResult(verdict="consistent")

    def fake_build_judge(payload, *, home, max_pairs):
        captured["payload"] = payload
        captured["home"] = home
        captured["max_pairs"] = max_pairs
        return FakeJudge(max_pairs)

    monkeypatch.setattr("kblint.server.jobs.build_judge", fake_build_judge)

    app = create_app(
        static_dir=tmp_path / "static",
        allowed_roots=[tmp_path],
        store=store,
        job_manager=job_manager,
    )
    client = TestClient(app)

    resp = client.post(
        "/api/runs",
        json={
            "source": {"type": "files", "path": str(kb)},
            "judge": {"model": "qwen3:4b"},
            "judge_max_pairs": 7,
        },
    )
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]

    detail = client.get(f"/api/runs/{run_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["status"] == "done"
    assert data["judge_model"] == "qwen3:4b"
    assert data["report"]["judge_meta"]["enabled"] is True

    assert captured["max_pairs"] == 7
    assert captured["home"] == store.home
    assert captured["payload"].model == "qwen3:4b"


def test_judge_unavailable_fails_run(store, job_manager, tmp_path, monkeypatch):
    kb = _write_clean_kb(tmp_path)

    class UnavailableJudge:
        model = "qwen3:4b"
        prompt_version = "v1"
        max_pairs = 100
        cache_hits = 0

        def check_ready(self) -> None:
            raise JudgeUnavailableError("无法连接 Ollama：连接被拒绝")

        def review(self, kind: str, a_text: str, b_text: str):
            raise AssertionError("review 不应被调用")

    def fake_build_judge(payload, *, home, max_pairs):
        return UnavailableJudge()

    monkeypatch.setattr("kblint.server.jobs.build_judge", fake_build_judge)

    app = create_app(
        static_dir=tmp_path / "static",
        allowed_roots=[tmp_path],
        store=store,
        job_manager=job_manager,
    )
    client = TestClient(app)

    resp = client.post(
        "/api/runs",
        json={
            "source": {"type": "files", "path": str(kb)},
            "judge": {"model": "qwen3:4b"},
        },
    )
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]

    detail = client.get(f"/api/runs/{run_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["status"] == "failed"
    assert "无法连接 Ollama" in data["error"]
    assert data["report"] is None
