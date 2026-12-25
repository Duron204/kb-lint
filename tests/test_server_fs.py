"""本地目录白名单 ``/api/fs/*`` 与判官状态 ``/api/judge/status`` 的测试。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from kblint.server import paths
from kblint.server.app import create_app

JUDGE_BASE = "http://judge.test:11434"


def _make_dir_link(link: Path, target: Path) -> bool:
    """创建指向目录的符号链接；Windows 无权限时回退为目录联接（junction）。"""
    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except OSError:
        pass
    if os.name == "nt":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0:
            return True
    pytest.skip("当前环境无法创建符号链接/目录联接")
    return False


def test_allowed_roots_env_and_default(tmp_path, monkeypatch):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()

    roots = paths.allowed_roots(f" {a}{os.pathsep}{b}{os.pathsep}{a}{os.pathsep} ", cwd=tmp_path)
    assert roots == [a.resolve(), b.resolve()]

    assert paths.allowed_roots("", cwd=tmp_path) == [tmp_path.resolve()]
    assert paths.allowed_roots("   " + os.pathsep + "  ", cwd=tmp_path) == [tmp_path.resolve()]

    monkeypatch.setenv("KBLINT_ALLOWED_ROOTS", f"{a}{os.pathsep}{b}")
    assert paths.allowed_roots(cwd=tmp_path) == [a.resolve(), b.resolve()]

    monkeypatch.delenv("KBLINT_ALLOWED_ROOTS", raising=False)
    assert paths.allowed_roots(cwd=tmp_path) == [tmp_path.resolve()]


def test_roots_payload_direct(tmp_path):
    kb = tmp_path / "kb"
    (kb / "a").mkdir(parents=True)
    (kb / "b").mkdir()
    (kb / ".hidden").mkdir()
    (kb / "file.md").write_text("x", encoding="utf-8")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()

    payload = paths.roots_payload([tmp_path, tmp_path / "missing"])
    assert payload["separator"] == os.pathsep
    assert payload["roots"][0]["path"] == str(tmp_path)
    assert payload["roots"][0]["name"] == tmp_path.name
    assert payload["roots"][0]["dirs"] == ["a", "b", "kb"]
    assert payload["roots"][0]["exists"] is True
    assert payload["roots"][0]["readable"] is True
    assert payload["roots"][0]["error"] is None
    assert payload["roots"][1]["path"] == str(tmp_path / "missing")
    assert payload["roots"][1]["dirs"] == []
    assert payload["roots"][1]["exists"] is False
    assert payload["roots"][1]["readable"] is False
    assert "目录不存在" in payload["roots"][1]["error"]


def test_roots_endpoint_lists_roots_and_subdirs(tmp_path):
    kb = tmp_path / "kb"
    (kb / "a").mkdir(parents=True)
    (kb / "b").mkdir()
    (kb / ".hidden").mkdir()
    (kb / "file.md").write_text("x", encoding="utf-8")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()

    client = TestClient(create_app(static_dir=tmp_path / "static", allowed_roots=[tmp_path]))
    resp = client.get("/api/fs/roots")
    assert resp.status_code == 200
    data = resp.json()
    assert data["separator"] == os.pathsep
    assert data["roots"][0]["path"] == str(tmp_path.resolve())
    assert data["roots"][0]["dirs"] == ["a", "b", "kb"]
    assert data["roots"][0]["exists"] is True
    assert data["roots"][0]["readable"] is True
    assert data["roots"][0]["error"] is None


def test_list_endpoint_browses_within_root(tmp_path):
    kb = tmp_path / "kb"
    (kb / "a").mkdir(parents=True)
    (kb / "b").mkdir()
    (kb / ".hidden").mkdir()
    (kb / "file.md").write_text("x", encoding="utf-8")

    client = TestClient(create_app(static_dir=tmp_path / "static", allowed_roots=[tmp_path]))

    resp = client.get("/api/fs/list", params={"path": str(kb)})
    assert resp.status_code == 200
    assert resp.json() == {
        "path": str(kb.resolve()),
        "parent": str(tmp_path.resolve()),
        "dirs": ["a", "b"],
    }

    resp = client.get("/api/fs/list", params={"path": str(tmp_path)})
    assert resp.status_code == 200
    assert resp.json() == {
        "path": str(tmp_path.resolve()),
        "parent": None,
        "dirs": ["kb"],
    }

    # 缺少 path 参数 → FastAPI 默认 422。
    resp = client.get("/api/fs/list")
    assert resp.status_code == 422


def test_path_escape_variants_rejected(tmp_path):
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    (allowed / "kb" / "a").mkdir(parents=True)
    outside.mkdir()

    client = TestClient(create_app(static_dir=tmp_path / "static", allowed_roots=[allowed]))

    # `..` 逃逸到白名单外。
    resp = client.get("/api/fs/list", params={"path": str(allowed / "..")})
    assert resp.status_code == 400
    assert "不在允许的目录范围" in resp.json()["detail"]

    # 白名单外的绝对路径。
    resp = client.get("/api/fs/list", params={"path": str(outside)})
    assert resp.status_code == 400
    assert "不在允许的目录范围" in resp.json()["detail"]

    # 符号链接 / 目录联接指向白名单外。
    link = allowed / "escape-link"
    _make_dir_link(link, outside)
    with pytest.raises(paths.PathNotAllowedError):
        paths.resolve_allowed(str(link), [allowed])
    resp = client.get("/api/fs/list", params={"path": str(link)})
    assert resp.status_code == 400
    assert "不在允许的目录范围" in resp.json()["detail"]

    # 相对路径相对 roots[0] 解析成功。
    resp = client.get("/api/fs/list", params={"path": "kb/a"})
    assert resp.status_code == 200
    assert resp.json()["path"] == str((allowed / "kb" / "a").resolve())


def test_resolve_allowed_empty_and_primitives(tmp_path):
    allowed = tmp_path / "allowed"
    (allowed / "kb").mkdir(parents=True)
    assert paths.resolve_allowed("", [allowed]) == allowed.resolve()
    assert paths.resolve_allowed(".", [allowed]) == allowed.resolve()
    assert paths.resolve_allowed("kb", [allowed]) == (allowed / "kb").resolve()
    # 文件不存在时 resolve_allowed 不报错（存在性由调用方判断）。
    assert paths.resolve_allowed("missing", [allowed]) == (allowed / "missing").resolve()


def test_list_missing_dir_returns_400(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    (allowed / "file.md").write_text("x", encoding="utf-8")

    client = TestClient(create_app(static_dir=tmp_path / "static", allowed_roots=[allowed]))

    resp = client.get("/api/fs/list", params={"path": str(allowed / "nope")})
    assert resp.status_code == 400
    assert "目录不存在" in resp.json()["detail"]

    resp = client.get("/api/fs/list", params={"path": str(allowed / "file.md")})
    assert resp.status_code == 400
    assert "目录不存在" in resp.json()["detail"]


def test_list_nul_byte_path_returns_400(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    client = TestClient(create_app(static_dir=tmp_path / "static", allowed_roots=[allowed]))

    with pytest.raises(paths.PathNotAllowedError):
        paths.resolve_allowed("abc\x00def", [allowed])

    for bad_path in ("\x00", "abc\x00def"):
        resp = client.get("/api/fs/list", params={"path": bad_path})
        assert resp.status_code == 400
        assert "路径无效" in resp.json()["detail"]


def test_docs_and_redoc_not_served(tmp_path):
    client = TestClient(create_app(static_dir=tmp_path / "static"))

    for route in ("/docs", "/redoc"):
        resp = client.get(route)
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        assert "swagger" not in resp.text.lower()
        assert "redoc" not in resp.text.lower()


def test_lazy_defaults_use_env_changes(tmp_path, monkeypatch):
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()

    # 同一个 client：环境变量变更必须在后续请求里即刻生效（而非构造时固化）。
    monkeypatch.setenv("KBLINT_ALLOWED_ROOTS", str(root_a))
    client = TestClient(create_app(static_dir=tmp_path / "static"))
    assert client.get("/api/fs/roots").json()["roots"][0]["path"] == str(root_a.resolve())

    monkeypatch.setenv("KBLINT_ALLOWED_ROOTS", str(root_b))
    assert client.get("/api/fs/roots").json()["roots"][0]["path"] == str(root_b.resolve())

    judge_base_a = "http://judge-a.test:11434"
    judge_base_b = "http://judge-b.test:11434"
    monkeypatch.setenv("OLLAMA_BASE_URL", judge_base_a)
    with respx.mock(assert_all_called=True) as mock:
        mock.route(method="GET", url=f"{judge_base_a}/api/tags").mock(
            return_value=httpx.Response(200, json={"models": []})
        )
        mock.route(method="GET", url=f"{judge_base_b}/api/tags").mock(
            return_value=httpx.Response(200, json={"models": []})
        )
        data_a = client.get("/api/judge/status").json()
        monkeypatch.setenv("OLLAMA_BASE_URL", judge_base_b)
        data_b = client.get("/api/judge/status").json()
    assert data_a["base_url"] == judge_base_a
    assert data_a["available"] is True
    assert data_b["base_url"] == judge_base_b
    assert data_b["available"] is True


def test_judge_status_available_with_models(tmp_path):
    with respx.mock(assert_all_called=True) as mock:
        mock.route(method="GET", url=f"{JUDGE_BASE}/api/tags").mock(
            return_value=httpx.Response(
                200,
                json={"models": [{"name": "qwen3:4b"}, {"name": "qwen3:8b"}]},
            )
        )
        client = TestClient(
            create_app(static_dir=tmp_path / "static", judge_base_url=JUDGE_BASE)
        )
        resp = client.get("/api/judge/status")

    assert resp.status_code == 200
    assert resp.json() == {
        "available": True,
        "base_url": JUDGE_BASE,
        "models": ["qwen3:4b", "qwen3:8b"],
        "error": None,
    }


def test_judge_status_filters_non_string_model_names(tmp_path):
    with respx.mock(assert_all_called=True) as mock:
        mock.route(method="GET", url=f"{JUDGE_BASE}/api/tags").mock(
            return_value=httpx.Response(
                200,
                json={"models": [{"name": "qwen3:4b"}, {"name": 123}, "bad", {}]},
            )
        )
        client = TestClient(
            create_app(static_dir=tmp_path / "static", judge_base_url=JUDGE_BASE)
        )
        data = client.get("/api/judge/status").json()

    assert data["available"] is True
    assert data["models"] == ["qwen3:4b"]


def test_judge_status_unreachable_returns_200_false(tmp_path):
    with respx.mock(assert_all_called=True) as mock:
        mock.route(method="GET", url=f"{JUDGE_BASE}/api/tags").mock(
            side_effect=httpx.ConnectError("boom")
        )
        client = TestClient(
            create_app(static_dir=tmp_path / "static", judge_base_url=JUDGE_BASE)
        )
        resp = client.get("/api/judge/status")

    assert resp.status_code == 200
    data = resp.json()
    assert data["available"] is False
    assert data["base_url"] == JUDGE_BASE
    assert data["models"] == []
    assert isinstance(data["error"], str) and data["error"]
    assert "无法连接 Ollama" in data["error"]
    assert "请确认 Ollama 已启动" in data["error"]
    assert "Traceback" not in data["error"]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, text="service unavailable"),
        httpx.Response(200, text="not-json"),
        httpx.Response(200, json={"models": "not-a-list"}),
    ],
)
def test_judge_status_bad_responses_return_200_false(tmp_path, response):
    with respx.mock(assert_all_called=True) as mock:
        mock.route(method="GET", url=f"{JUDGE_BASE}/api/tags").mock(return_value=response)
        client = TestClient(
            create_app(static_dir=tmp_path / "static", judge_base_url=JUDGE_BASE)
        )
        resp = client.get("/api/judge/status")

    assert resp.status_code == 200
    data = resp.json()
    assert data["available"] is False
    assert data["models"] == []
    assert "无法连接 Ollama" in data["error"]
