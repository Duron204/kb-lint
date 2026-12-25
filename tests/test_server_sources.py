"""``POST /api/sources/test`` 与请求模型校验辅助函数测试。"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from kblint.server.app import create_app
from kblint.server.jobs import JobManager
from kblint.server.schemas import (
    JudgePayload,
    RunRequest,
    SourcePayload,
    SourceValidationError,
    ThresholdsPayload,
    build_source_config,
    build_thresholds,
    validate_http_url,
    validate_run_request,
)
from kblint.store import RunStore

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _envelope(data, *, page=1, has_more=False, total=None):
    return {
        "data": data,
        "has_more": has_more,
        "limit": 100,
        "page": page,
        "total": len(data) if total is None else total,
    }


@pytest.fixture
def client_factory(tmp_path):
    managers: list[JobManager] = []

    def _factory(roots: list[Path]) -> TestClient:
        store = RunStore(tmp_path / "home")
        manager = JobManager(store, sync=True)
        managers.append(manager)
        app = create_app(
            static_dir=tmp_path / "static",
            allowed_roots=roots,
            store=store,
            job_manager=manager,
        )
        return TestClient(app)

    yield _factory
    for manager in managers:
        manager.shutdown(wait=True)


def test_sources_test_files_ok(client_factory):
    client = client_factory([EXAMPLES])
    dirty = EXAMPLES / "dirty-kb"

    resp = client.post("/api/sources/test", json={"type": "files", "path": str(dirty)})

    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["label"] == f"files:{dirty.resolve()}"
    assert data["documents"] >= 5
    assert data["chunks"] >= 8


def test_sources_test_files_rejects_outside_roots_and_missing(tmp_path, client_factory):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    client = client_factory([allowed])

    resp = client.post("/api/sources/test", json={"type": "files", "path": str(outside)})
    assert resp.status_code == 400
    assert "不在允许的目录范围" in resp.json()["detail"]

    resp = client.post(
        "/api/sources/test",
        json={"type": "files", "path": str(allowed / "no-such-dir")},
    )
    assert resp.status_code == 400
    assert "本地目录不存在" in resp.json()["detail"]


def test_sources_test_dify_ok_mocked(client_factory):
    client = client_factory([EXAMPLES])
    doc_page = _envelope(
        [{"id": "doc-a", "name": "差旅制度", "updated_at": 1735689600, "position": 1}],
        total=1,
    )
    seg_page = _envelope(
        [
            {
                "id": "a-seg-1",
                "document_id": "doc-a",
                "content": "住宿报销上限 800 元/晚。",
                "position": 1,
                "updated_at": 1735776000,
            }
        ],
        total=1,
    )
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/v1/datasets/ds/documents":
            return httpx.Response(200, json=doc_page)
        if request.url.path == "/v1/datasets/ds/documents/doc-a/segments":
            return httpx.Response(200, json=seg_page)
        return httpx.Response(404, json={"message": "not found"})

    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(side_effect=handler)
        resp = client.post(
            "/api/sources/test",
            json={
                "type": "dify",
                "base_url": "http://dify.test/v1",
                "dataset_id": "ds",
                "api_key": "test-key",
            },
        )

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "label": "dify:ds", "documents": 1, "chunks": 1}
    assert len(requests) == 2
    assert all(r.headers.get("authorization") == "Bearer test-key" for r in requests)
    assert "test-key" not in resp.text


def test_sources_test_dify_401_returns_ok_false_without_key(client_factory):
    client = client_factory([EXAMPLES])

    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(
            return_value=httpx.Response(
                401, json={"code": "unauthorized", "message": "Access token is invalid"}
            )
        )
        resp = client.post(
            "/api/sources/test",
            json={
                "type": "dify",
                "base_url": "http://dify.test/v1",
                "dataset_id": "ds",
                "api_key": "test-key",
            },
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is False
    assert isinstance(data["error"], str) and data["error"]
    assert "test-key" not in data["error"]
    assert "test-key" not in resp.text


def test_sources_test_validation_and_bad_payloads(client_factory):
    client = client_factory([EXAMPLES])

    resp = client.post("/api/sources/test", json={"type": "dify", "api_key": "k"})
    assert resp.status_code == 400
    assert "dataset_id" in resp.json()["detail"]

    resp = client.post("/api/sources/test", json={"type": "qdrant", "collection": "c"})
    assert resp.status_code == 400
    assert "url" in resp.json()["detail"]

    resp = client.post("/api/sources/test", json={"type": "unknown"})
    assert resp.status_code == 422

    resp = client.post(
        "/api/sources/test",
        json={"type": "files", "path": str(EXAMPLES / "dirty-kb"), "extra_field": 1},
    )
    assert resp.status_code == 422


def test_build_thresholds_defaults_and_validation():
    thresholds = build_thresholds(ThresholdsPayload())
    assert thresholds.fail_under is None
    assert thresholds.fail_on == "critical"
    assert thresholds.fail_on_unverified is False
    assert thresholds.fail_on_empty is True
    assert build_thresholds(ThresholdsPayload(fail_on_empty=False)).fail_on_empty is False

    with pytest.raises(SourceValidationError) as excinfo:
        build_thresholds(ThresholdsPayload(fail_on="bogus"))
    assert "无效的 fail_on 值" in str(excinfo.value)

    for invalid in (-1, 101):
        with pytest.raises(SourceValidationError) as excinfo:
            build_thresholds(ThresholdsPayload(fail_under=invalid))
        assert "0–100" in str(excinfo.value)

    for valid in (0, 80, 100):
        assert build_thresholds(ThresholdsPayload(fail_under=valid)).fail_under == valid


def test_validate_run_request_rejects_negative_limits():
    req = RunRequest(source=SourcePayload(type="files", path="."))
    validate_run_request(req)

    with pytest.raises(SourceValidationError):
        validate_run_request(
            RunRequest(
                source=SourcePayload(type="files", path="."),
                max_candidates=-1,
            )
        )
    with pytest.raises(SourceValidationError):
        validate_run_request(
            RunRequest(
                source=SourcePayload(type="files", path="."),
                judge_max_pairs=-1,
            )
        )


@pytest.mark.parametrize(
    "bad",
    [
        "ftp://example.com/x",
        "file:///etc/passwd",
        "http://user:pass@example.com",
        "http://example.com:99999",
        "http://",
        "http://exa mple.com",
        "example.com:6333",
        "",
    ],
)
def test_validate_http_url_rejects_unsafe_values(bad):
    with pytest.raises(SourceValidationError):
        validate_http_url(bad, label="测试地址")


@pytest.mark.parametrize(
    "good",
    [
        "http://localhost:11434",
        "https://qdrant.example.com",
        "http://127.0.0.1:8000/v1",
        "http://[::1]:6333",
    ],
)
def test_validate_http_url_accepts_http_and_https(good):
    assert validate_http_url(good, label="测试地址") == good


def test_build_source_config_validates_dify_and_qdrant_urls(tmp_path):
    with pytest.raises(SourceValidationError) as excinfo:
        build_source_config(
            SourcePayload(type="dify", base_url="file:///etc/passwd", dataset_id="d1"),
            [tmp_path],
        )
    assert "dify base_url" in str(excinfo.value)

    with pytest.raises(SourceValidationError) as excinfo:
        build_source_config(
            SourcePayload(type="qdrant", url="http://u:p@localhost:6333", collection="c"),
            [tmp_path],
        )
    assert "qdrant url" in str(excinfo.value)

    with pytest.raises(SourceValidationError) as excinfo:
        build_source_config(
            SourcePayload(type="qdrant", url="localhost:6333", collection="c"),
            [tmp_path],
        )
    assert "http://" in str(excinfo.value)


def test_validate_run_request_validates_judge_base_url():
    req = RunRequest(
        source=SourcePayload(type="files", path="."),
        judge=JudgePayload(model="qwen3:4b", base_url="ftp://localhost:11434"),
    )
    with pytest.raises(SourceValidationError) as excinfo:
        validate_run_request(req)
    assert "judge base_url" in str(excinfo.value)


def test_sources_test_rejects_invalid_qdrant_url_with_400(client_factory):
    client = client_factory([EXAMPLES])
    resp = client.post(
        "/api/sources/test",
        json={"type": "qdrant", "url": "file:///etc/passwd", "collection": "c"},
    )
    assert resp.status_code == 400
    assert "qdrant url" in resp.json()["detail"]
