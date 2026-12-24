"""FastAPI 应用骨架、静态托管与 ``kblint serve`` 的测试。"""

from __future__ import annotations

import pytest
import uvicorn
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from kblint.cli import app
from kblint.config import KblintConfig, SourceConfig, Thresholds
from kblint.connectors import FilesConnector
from kblint.server import create_app as exported_create_app
from kblint.server.app import DEFAULT_STATIC_DIR, create_app
from kblint.server.jobs import JobManager
from kblint.store import RunStore

runner = CliRunner()


def _combined(result) -> str:
    return result.output + (result.stderr or "")


def test_health(tmp_path):
    client = TestClient(create_app(static_dir=tmp_path))
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": "0.1.1"}


def test_static_missing_shows_chinese_placeholder(tmp_path):
    client = TestClient(create_app(static_dir=tmp_path))

    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "前端尚未构建" in resp.text
    assert "npm run build" in resp.text
    assert "http" not in resp.text

    resp = client.get("/assets/x.js")
    assert resp.status_code == 404

    resp = client.get("/history")
    assert resp.status_code == 200
    assert "前端尚未构建" in resp.text

    resp = client.get("/api/unknown")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json() == {"detail": "Not Found"}

    # static_dir 不存在时也不应崩溃。
    missing_client = TestClient(create_app(static_dir=tmp_path / "no-such-dir"))
    resp = missing_client.get("/")
    assert resp.status_code == 200
    assert "前端尚未构建" in resp.text


def test_static_built_serves_index_assets_and_spa_fallback(tmp_path):
    index_html = '<!DOCTYPE html><html><body><div id="app"></div></body></html>'
    (tmp_path / "index.html").write_text(index_html, encoding="utf-8")
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (assets_dir / "app.js").write_text('console.log("ok")', encoding="utf-8")

    client = TestClient(create_app(static_dir=tmp_path))

    resp = client.get("/")
    assert resp.status_code == 200
    assert '<div id="app">' in resp.text

    resp = client.get("/assets/app.js")
    assert resp.status_code == 200
    assert 'console.log("ok")' in resp.text

    resp = client.get("/runs/abc")
    assert resp.status_code == 200
    assert '<div id="app">' in resp.text

    resp = client.get("/assets/missing.js")
    assert resp.status_code == 404

    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": "0.1.1"}

    resp = client.get("/api/nope")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/json")


def test_create_app_default_static_dir_is_package_dir():
    assert exported_create_app is create_app
    assert DEFAULT_STATIC_DIR.name == "static"
    assert DEFAULT_STATIC_DIR.parent.name == "server"
    client = TestClient(create_app())
    resp = client.get("/")
    assert resp.status_code == 200


def test_lifespan_shuts_down_job_manager_on_exit(tmp_path):
    store = RunStore(tmp_path / "home")
    manager = JobManager(store, max_workers=1)
    app = create_app(static_dir=tmp_path / "static", store=store, job_manager=manager)

    with TestClient(app) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200

    # 退出 lifespan 后执行器已关闭：再次提交任务应抛出 RuntimeError。
    connector = FilesConnector(str(tmp_path))
    config = KblintConfig(source=SourceConfig(type="files", path=str(tmp_path)))
    with pytest.raises(RuntimeError):
        manager.submit(
            connector=connector,
            judge=None,
            config=config,
            thresholds=Thresholds(),
        )


def test_serve_warns_on_public_host_and_calls_uvicorn(monkeypatch):
    calls: list[dict] = []

    def fake_run(app_obj, **kwargs):
        calls.append({"app": app_obj, **kwargs})

    monkeypatch.setattr(uvicorn, "run", fake_run)

    result = runner.invoke(app, ["serve", "--host", "0.0.0.0", "--port", "9000"])
    assert result.exit_code == 0
    assert "警告" in _combined(result)
    assert len(calls) == 1
    assert calls[0]["host"] == "0.0.0.0"
    assert calls[0]["port"] == 9000


def test_serve_defaults_to_loopback(monkeypatch):
    calls: list[dict] = []

    def fake_run(app_obj, **kwargs):
        calls.append({"app": app_obj, **kwargs})

    monkeypatch.setattr(uvicorn, "run", fake_run)

    result = runner.invoke(app, ["serve"])
    assert result.exit_code == 0
    assert "警告" not in _combined(result)
    assert len(calls) == 1
    assert calls[0]["host"] == "127.0.0.1"
    assert calls[0]["port"] == 8000
