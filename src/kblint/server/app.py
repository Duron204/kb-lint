"""FastAPI 应用：健康检查、体检 API 与前端静态产物托管。"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from kblint import __version__
from kblint.config import KblintConfig, RuleOptions
from kblint.connectors import ConnectorError, build_source
from kblint.server import jobs, paths
from kblint.server.schemas import (
    RunRequest,
    SourcePayload,
    SourceValidationError,
    build_source_config,
    build_thresholds,
    validate_run_request,
)
from kblint.store import RunRecord, RunStore

DEFAULT_STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_ALLOWED_HOSTS = ("localhost", "127.0.0.1", "::1", "testserver")
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

logger = logging.getLogger("kblint.server")

# 导出格式 → (报告文件名, media_type)
_EXPORT_FILES: dict[str, tuple[str, str]] = {
    "html": ("report.html", "text/html; charset=utf-8"),
    "json": ("report.json", "application/json"),
    "md": ("fix-queue.md", "text/markdown; charset=utf-8"),
}

_PLACEHOLDER_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>kblint Web 控制台</title>
</head>
<body>
  <main>
    <h1>KB Lint Web 控制台</h1>
    <p>前端尚未构建。推荐直接用 Docker Compose 启动（会构建并托管前端）：</p>
    <pre><code>docker compose up -d --build</code></pre>
    <p>源码开发时可在仓库根目录执行 <code>cd web &amp;&amp; npm ci &amp;&amp; npm run build</code> 构建静态资源。</p>
  </main>
</body>
</html>
"""


def _is_reserved_path(full_path: str) -> bool:
    """判断路径是否属于 ``/api`` 或 ``/assets`` 命名空间（不得回退到前端页面）。"""
    first_segment = full_path.split("/", 1)[0]
    return first_segment in {"api", "assets"}


def _allowed_hosts() -> set[str]:
    raw = os.environ.get("KBLINT_ALLOWED_HOSTS", "")
    entries = [item.strip().lower() for item in raw.split(",") if item.strip()]
    hosts = set(entries) if entries else set(DEFAULT_ALLOWED_HOSTS)
    return {host.strip("[]") for host in hosts}


def _split_host_port(value: str) -> tuple[str, int | None] | None:
    """解析 ``host[:port]``（含 IPv6 方括号形式），非法时返回 None。"""
    from urllib.parse import urlsplit

    if not value or any(ch.isspace() or ch in "/\\@?#" for ch in value):
        return None
    try:
        parsed = urlsplit(f"//{value}")
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return None
    if not hostname or parsed.path or parsed.query or parsed.fragment:
        return None
    return hostname.lower(), port


def _origin_host_port(origin: str) -> tuple[str, int | None] | None:
    from urllib.parse import urlsplit

    if not origin or origin.lower() == "null":
        return None
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if port is None:
        port = 443 if parsed.scheme.lower() == "https" else 80
    return parsed.hostname.lower(), port


def _origin_port_matches(host_port: int | None, origin_port: int) -> bool:
    """Host 头带端口时要求与 Origin 端口一致；未带端口时只接受 80/443（兼容反代 TLS）。"""
    if host_port is None:
        return origin_port in {80, 443}
    return origin_port == host_port


def create_app(
    *,
    static_dir: Path | None = None,
    allowed_roots: list[Path] | None = None,
    judge_base_url: str | None = None,
    store: RunStore | None = None,
    job_manager: jobs.JobManager | None = None,
) -> FastAPI:
    """创建 FastAPI 应用；默认参数在请求时惰性解析，便于环境变量变更生效。"""
    resolved_static_dir = static_dir if static_dir is not None else DEFAULT_STATIC_DIR
    index_file = resolved_static_dir / "index.html"
    has_index = index_file.is_file()
    assets_dir = resolved_static_dir / "assets"

    resolved_store = store if store is not None else RunStore()
    resolved_job_manager = (
        job_manager if job_manager is not None else jobs.JobManager(resolved_store)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            interrupted = resolved_store.fail_interrupted_runs()
        except Exception as exc:  # noqa: BLE001 - 启动回收失败不应阻止服务启动
            logger.warning("回收中断的体检记录失败：%s", exc)
        else:
            if interrupted:
                logger.warning(
                    "检测到 %d 条因服务重启而中断的体检记录，已标记为 failed",
                    len(interrupted),
                )
        for root in _roots():
            if not root.exists() or not root.is_dir():
                logger.warning(
                    "允许访问的根目录不存在或不是目录：%s（请检查 Docker 挂载与 KBLINT_ALLOWED_ROOTS）",
                    root,
                )
            elif not os.access(root, os.R_OK | os.X_OK):
                logger.warning(
                    "允许访问的根目录不可读：%s（请检查目录权限）", root
                )
        try:
            yield
        finally:
            app.state.job_manager.shutdown(wait=False)

    app = FastAPI(title="kblint", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.store = resolved_store
    app.state.job_manager = resolved_job_manager
    app.state.roots = allowed_roots

    @app.middleware("http")
    async def host_and_origin_guard(request: Request, call_next):
        allowed = _allowed_hosts()
        host_header = request.headers.get("host", "")
        parsed_host = _split_host_port(host_header)
        if parsed_host is None:
            return JSONResponse({"detail": "缺少或无效的 Host 请求头"}, status_code=403)
        host_name, host_port = parsed_host
        if host_name not in allowed:
            return JSONResponse(
                {"detail": f"Host 不在允许列表内：{host_name}（可设置 KBLINT_ALLOWED_HOSTS）"},
                status_code=403,
            )
        if request.method in _UNSAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None:
                parsed_origin = _origin_host_port(origin)
                if parsed_origin is None:
                    return JSONResponse(
                        {"detail": "Origin 请求头无效"}, status_code=403
                    )
                origin_name, origin_port = parsed_origin
                if origin_name != host_name or not _origin_port_matches(
                    host_port, origin_port
                ):
                    return JSONResponse(
                        {"detail": "Origin 与当前站点不一致，已拒绝跨站写请求"},
                        status_code=403,
                    )
        return await call_next(request)

    def _roots() -> list[Path]:
        if app.state.roots is not None:
            return app.state.roots
        return paths.allowed_roots()

    def _judge_base() -> str:
        if judge_base_url is not None:
            return judge_base_url
        return os.environ.get("OLLAMA_BASE_URL") or jobs.DEFAULT_OLLAMA_BASE_URL

    def _require_record(run_id: str) -> RunRecord:
        record = app.state.store.get_run(run_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"未找到体检记录：{run_id}")
        return record

    def _read_report(run_id: str) -> dict | None:
        path = app.state.store.run_dir(run_id) / "report.json"
        if not path.is_file():
            return None
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return report if isinstance(report, dict) else None

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/fs/roots")
    def fs_roots() -> dict:
        return paths.roots_payload(_roots())

    @app.get("/api/fs/list")
    def fs_list(path: str) -> dict:
        try:
            return paths.list_payload(path, _roots())
        except paths.PathNotAllowedError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except NotADirectoryError as exc:
            raise HTTPException(status_code=400, detail=f"目录不存在：{path}") from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.post("/api/sources/test")
    def sources_test(payload: SourcePayload) -> dict:
        try:
            source_cfg, api_key = build_source_config(payload, _roots())
            connector = build_source(source_cfg, RuleOptions(), api_key=api_key)
            documents = connector.fetch()
        except (paths.PathNotAllowedError, SourceValidationError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ConnectorError as exc:
            return {"ok": False, "error": str(exc)}
        return {
            "ok": True,
            "label": connector.label,
            "documents": len(documents),
            "chunks": sum(len(document.chunks) for document in documents),
        }

    @app.get("/api/judge/status")
    def judge_status() -> dict:
        base = _judge_base()
        try:
            # 与 OllamaJudge 保持一致：忽略环境变量里的代理设置。
            with httpx.Client(timeout=2.0, trust_env=False) as client:
                resp = client.get(f"{base.rstrip('/')}/api/tags")
            resp.raise_for_status()
            payload = resp.json()
            models_raw = payload.get("models") if isinstance(payload, dict) else None
            if not isinstance(models_raw, list):
                raise TypeError("响应缺少 models 列表")
            models = [
                m["name"]
                for m in models_raw
                if isinstance(m, dict) and isinstance(m.get("name"), str)
            ]
            return {"available": True, "base_url": base, "models": models, "error": None}
        except Exception as exc:  # noqa: BLE001 - 端点永不 500
            return {
                "available": False,
                "base_url": base,
                "models": [],
                "error": f"无法连接 Ollama：{exc}（请确认 Ollama 已启动）",
            }

    @app.post("/api/runs", status_code=202)
    def create_run(req: RunRequest) -> dict[str, str]:
        try:
            validate_run_request(req)
            source_cfg, api_key = build_source_config(req.source, _roots())
            thresholds = build_thresholds(req.thresholds)
            config = KblintConfig(source=source_cfg, max_candidates=req.max_candidates)
            connector = build_source(source_cfg, config.rules, api_key=api_key)
        except (paths.PathNotAllowedError, SourceValidationError, ConnectorError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        judge = (
            jobs.build_judge(
                req.judge, home=app.state.store.home, max_pairs=req.judge_max_pairs
            )
            if req.judge is not None
            else None
        )
        run_id = app.state.job_manager.submit(
            connector=connector,
            judge=judge,
            config=config,
            thresholds=thresholds,
        )
        return {"run_id": run_id}

    @app.get("/api/runs")
    def list_runs() -> dict:
        records = app.state.store.list_runs()
        return {"runs": [record.model_dump(exclude={"progress"}) for record in records]}

    @app.get("/api/runs/{run_id}/export")
    def export_run(
        run_id: str,
        format: Literal["html", "json", "md"],
    ) -> FileResponse:
        _require_record(run_id)
        filename, media_type = _EXPORT_FILES[format]
        path = app.state.store.run_dir(run_id) / filename
        if not path.is_file():
            raise HTTPException(status_code=404, detail=f"报告文件不存在：{filename}")
        return FileResponse(path, media_type=media_type, filename=filename)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        record = _require_record(run_id)
        payload = record.model_dump()
        payload["report"] = _read_report(run_id)
        return payload

    @app.delete("/api/runs/{run_id}")
    def delete_run(run_id: str) -> dict[str, bool]:
        record = _require_record(run_id)
        if record.status == "running":
            raise HTTPException(status_code=409, detail="体检仍在运行，暂不能删除")
        app.state.store.delete_run(run_id)
        return {"deleted": True}

    if has_index and assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    def _frontend_response() -> Response:
        if has_index:
            return FileResponse(index_file, media_type="text/html")
        return HTMLResponse(_PLACEHOLDER_HTML)

    @app.get("/", response_class=HTMLResponse)
    def index() -> Response:
        return _frontend_response()

    @app.get("/{full_path:path}", response_class=HTMLResponse)
    def spa_fallback(full_path: str) -> Response:
        if _is_reserved_path(full_path):
            raise HTTPException(status_code=404, detail="Not Found")
        return _frontend_response()

    return app
