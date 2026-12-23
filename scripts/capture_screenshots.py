"""用无头 Edge 截取 Web 控制台三张界面图（docs/images/*.png）。

用法::

    python scripts/capture_screenshots.py [--edge PATH] [--out docs/images]

流程：

1. 检查前端构建产物（``src/kblint/server/static``），缺失时提示先
   ``cd web && npm ci && npm run build`` 并以退出码 1 结束；
2. 把 ``examples/dirty-kb`` 复制到临时演示目录 ``~/kb-demo/docs``（截图里显示
   中性的本地路径，不暴露仓库所在位置），在临时目录创建 ``KBLINT_HOME``
   （不污染本机 ``~/.kblint``），用 ``create_app`` 起一个监听随机空闲端口的 uvicorn 线程；
3. 轮询 ``GET /api/health`` 直到 200；``POST /api/runs`` 体检
   ``~/kb-demo/docs``（确定性模式，不连 Ollama），轮询直到 ``done``；
4. 用无头 Edge 依次截取 ``/``、``/runs/<id>``、``/history``，输出
   ``console-new-run.png``、``console-run-detail.png``、``console-history.png``；
5. 结束后停止 uvicorn 并清理临时目录与 ``~/kb-demo``（若该目录已存在则报错，不会删除已有文件）。

找不到 Edge 时依次尝试 ``C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe``
与 ``C:/Program Files/Microsoft/Edge/Application/msedge.exe``。
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kblint.server.app import create_app
from kblint.server.jobs import JobManager
from kblint.store import RunStore

STATIC_DIR = ROOT / "src" / "kblint" / "server" / "static"
DEFAULT_OUT = ROOT / "docs" / "images"
EXAMPLE_SOURCE = ROOT / "examples" / "dirty-kb"
DEMO_DIR = Path.home() / "kb-demo"

EDGE_CANDIDATES = [
    Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
    Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe"),
]
WINDOW_SIZE = "1440,1200"
MIN_PNG_BYTES = 10_000
# 截图尝试序列：(虚拟时间预算毫秒, 额外 Edge 参数)
CAPTURE_ATTEMPTS: list[tuple[int, list[str]]] = [
    (8000, []),
    (12000, ["--run-all-compositor-stages-before-draw"]),
]

SHOTS: list[tuple[str, str]] = [
    ("/", "console-new-run.png"),
    ("/runs/{run_id}", "console-run-detail.png"),
    ("/history", "console-history.png"),
]


def find_edge(explicit: str | None = None) -> Path:
    """返回可用的 Edge 可执行文件路径；找不到时抛出 FileNotFoundError。"""
    if explicit:
        path = Path(explicit)
        if path.is_file():
            return path
        raise FileNotFoundError(f"指定的 Edge 不存在：{path}")
    for candidate in EDGE_CANDIDATES:
        if candidate.is_file():
            return candidate
    tried = "、".join(str(path) for path in EDGE_CANDIDATES)
    raise FileNotFoundError(f"找不到 Microsoft Edge（已尝试：{tried}），可用 --edge 指定路径")


def check_frontend_built(static_dir: Path) -> bool:
    """前端构建产物（index.html 与 assets/）是否存在。"""
    return (static_dir / "index.html").is_file() and (static_dir / "assets").is_dir()


def free_port() -> int:
    """找一个当前空闲的本地 TCP 端口。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_health(base_url: str, timeout: float = 30.0) -> None:
    """轮询 ``GET /api/health`` 直到返回 200；超时抛出 RuntimeError。"""
    deadline = time.monotonic() + timeout
    last_error = ""
    with httpx.Client(timeout=2.0, trust_env=False) as client:
        while time.monotonic() < deadline:
            try:
                response = client.get(f"{base_url}/api/health")
                if response.status_code == 200:
                    return
                last_error = f"HTTP {response.status_code}"
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(0.1)
    raise RuntimeError(f"服务未就绪（{base_url}/api/health）：{last_error}")


def create_example_run(base_url: str, source_dir: Path) -> str:
    """提交一次确定性模式体检（examples/dirty-kb），返回 run_id。"""
    payload = {"source": {"type": "files", "path": str(source_dir)}}
    with httpx.Client(timeout=10.0, trust_env=False) as client:
        response = client.post(f"{base_url}/api/runs", json=payload)
        if response.status_code != 202:
            raise RuntimeError(
                f"POST /api/runs 失败：HTTP {response.status_code} {response.text}"
            )
        return str(response.json()["run_id"])


def wait_run_done(base_url: str, run_id: str, timeout: float = 60.0) -> dict:
    """轮询 ``GET /api/runs/{id}`` 直到 done；failed 或超时抛出 RuntimeError。"""
    deadline = time.monotonic() + timeout
    last_status = ""
    with httpx.Client(timeout=10.0, trust_env=False) as client:
        while time.monotonic() < deadline:
            response = client.get(f"{base_url}/api/runs/{run_id}")
            if response.status_code != 200:
                raise RuntimeError(
                    f"GET /api/runs/{run_id} 失败：HTTP {response.status_code} {response.text}"
                )
            data = response.json()
            last_status = str(data.get("status"))
            if last_status == "done":
                return data
            if last_status == "failed":
                raise RuntimeError(f"体检失败：{data.get('error') or '未知错误'}")
            time.sleep(0.1)
    raise RuntimeError(f"等待体检完成超时（最后状态：{last_status or '未知'}）")


def _png_idat(png_bytes: bytes) -> bytes:
    """从 PNG 字节流中收集所有 IDAT 数据块的内容。"""
    chunks: list[bytes] = []
    offset = 8
    while offset + 8 <= len(png_bytes):
        length = int.from_bytes(png_bytes[offset : offset + 4], "big")
        chunk_type = png_bytes[offset + 4 : offset + 8]
        data_start = offset + 8
        data_end = data_start + length
        if data_end > len(png_bytes):
            break
        if chunk_type == b"IDAT":
            chunks.append(png_bytes[data_start:data_end])
        if chunk_type == b"IEND":
            break
        offset = data_end + 4
    return b"".join(chunks)


def png_looks_blank(png_bytes: bytes) -> bool:
    """粗查整图是否近乎单一颜色：解压后的扫描线字节种类过少视为空白。"""
    idat = _png_idat(png_bytes)
    if not idat:
        return True
    try:
        raw = zlib.decompress(idat)
    except zlib.error:
        return False
    return len(set(raw)) < 4


def png_is_usable(path: Path) -> bool:
    """PNG 存在、以 PNG 魔数开头、大于 10KB 且不是单一颜色。"""
    if not path.is_file():
        return False
    data = path.read_bytes()
    if len(data) <= MIN_PNG_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    return not png_looks_blank(data)


def capture_png(edge: Path, url: str, png_path: Path) -> None:
    """用无头 Edge 截一张图；失败时换更大虚拟时间预算重试，仍失败则报错。

    每次先截到同目录的临时文件，校验可用后再 ``os.replace`` 到 ``png_path``，
    避免中途失败时留下新旧混杂的图片。
    """
    png_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{png_path.stem}-", suffix=".png", dir=png_path.parent
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    errors: list[str] = []
    try:
        for budget_ms, extra_flags in CAPTURE_ATTEMPTS:
            tmp_path.unlink(missing_ok=True)
            user_data_dir = Path(tempfile.mkdtemp(prefix="kblint-edge-"))
            try:
                command = [
                    str(edge),
                    "--headless=new",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    f"--user-data-dir={user_data_dir}",
                    f"--window-size={WINDOW_SIZE}",
                    f"--virtual-time-budget={budget_ms}",
                    *extra_flags,
                    f"--screenshot={tmp_path.resolve()}",
                    url,
                ]
                completed = subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=120,
                )
                if png_is_usable(tmp_path):
                    os.replace(tmp_path, png_path)
                    return
                size = tmp_path.stat().st_size if tmp_path.is_file() else 0
                stderr = (completed.stderr or "").strip().splitlines()
                detail = stderr[-1] if stderr else f"退出码 {completed.returncode}"
                errors.append(f"budget={budget_ms} 产物不可用（{size} 字节；{detail}）")
            finally:
                shutil.rmtree(user_data_dir, ignore_errors=True)
        raise RuntimeError(f"截图失败：{url}：" + "；".join(errors))
    finally:
        tmp_path.unlink(missing_ok=True)


def _resolve_out(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = ROOT / path
    return path


def run(args: argparse.Namespace) -> int:
    edge = find_edge(args.edge)
    if not check_frontend_built(STATIC_DIR):
        print(
            "错误：缺少前端构建产物（src/kblint/server/static）。"
            "请先运行：cd web && npm ci && npm run build",
            file=sys.stderr,
        )
        return 1

    out_dir = _resolve_out(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if DEMO_DIR.exists():
        raise RuntimeError(f"演示目录已存在：{DEMO_DIR}，请先移走或删除后重试")
    demo_docs = DEMO_DIR / "docs"
    shutil.copytree(EXAMPLE_SOURCE, demo_docs)

    tmp_root = Path(tempfile.mkdtemp(prefix="kblint-shots-"))
    home = tmp_root / "home"
    previous_home = os.environ.get("KBLINT_HOME")
    os.environ["KBLINT_HOME"] = str(home)
    server: uvicorn.Server | None = None
    thread: threading.Thread | None = None
    job_manager: JobManager | None = None
    try:
        store = RunStore(home)
        job_manager = JobManager(store)
        app = create_app(
            static_dir=STATIC_DIR,
            allowed_roots=[DEMO_DIR],
            judge_base_url="http://127.0.0.1:1",
            store=store,
            job_manager=job_manager,
        )
        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        )
        thread = threading.Thread(target=server.run, name="kblint-shots-server", daemon=True)
        thread.start()
        wait_health(base_url)
        run_id = create_example_run(base_url, demo_docs)
        wait_run_done(base_url, run_id)

        written: list[Path] = []
        for route, filename in SHOTS:
            url = base_url + route.format(run_id=run_id)
            png_path = out_dir / filename
            capture_png(edge, url, png_path)
            written.append(png_path)
        for png_path in written:
            print(f"{png_path}（{png_path.stat().st_size} 字节）")
        return 0
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=5)
        if job_manager is not None:
            job_manager.shutdown(wait=False)
        if previous_home is None:
            os.environ.pop("KBLINT_HOME", None)
        else:
            os.environ["KBLINT_HOME"] = previous_home
        shutil.rmtree(tmp_root, ignore_errors=True)
        shutil.rmtree(DEMO_DIR, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="用无头 Edge 截取 kblint Web 控制台界面图")
    parser.add_argument("--edge", default=None, help="Edge 可执行文件路径（默认自动查找）")
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT),
        help="PNG 输出目录（默认：docs/images，相对仓库根解析）",
    )
    args = parser.parse_args(argv)
    try:
        return run(args)
    except httpx.HTTPError as exc:
        print(f"错误：HTTP 请求失败：{exc}", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
