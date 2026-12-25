"""本地目录白名单解析与目录浏览辅助函数。"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path


class PathNotAllowedError(ValueError):
    """请求路径不在白名单目录范围内。"""


def allowed_roots(env_value: str | None = None, cwd: Path | None = None) -> list[Path]:
    """从环境变量解析允许访问的根目录列表；未配置时默认当前工作目录。"""
    raw = os.environ.get("KBLINT_ALLOWED_ROOTS", "") if env_value is None else env_value
    roots: list[Path] = []
    for item in raw.split(os.pathsep):
        stripped = item.strip()
        if not stripped:
            continue
        resolved = Path(stripped).expanduser().resolve()
        if resolved not in roots:
            roots.append(resolved)
    if not roots:
        roots.append((cwd or Path.cwd()).resolve())
    return roots


def resolve_allowed(path_str: str, roots: Sequence[Path]) -> Path:
    """将用户给定路径解析为绝对路径，并校验其位于白名单根目录之内。"""
    candidate = Path(path_str or ".").expanduser()
    if not candidate.is_absolute() and roots:
        candidate = roots[0] / candidate
    try:
        resolved = candidate.resolve()
    except (ValueError, OSError) as exc:
        raise PathNotAllowedError(f"路径无效：{path_str}") from exc
    for root in roots:
        resolved_root = root.resolve()
        if resolved == resolved_root or resolved_root in resolved.parents:
            return resolved
    raise PathNotAllowedError(f"路径不在允许的目录范围内：{path_str}")


def _read_dirs(path: Path) -> tuple[list[str], str | None]:
    """读取目录下一级非隐藏子目录；返回 (目录名, 错误信息)。"""
    if not path.exists():
        return [], f"目录不存在：{path}（请检查 Docker 挂载或 KBLINT_DOCS_DIR）"
    if not path.is_dir():
        return [], f"不是目录：{path}"
    try:
        entries = list(path.iterdir())
    except OSError as exc:
        reason = exc.strerror or str(exc) or "权限不足"
        return [], f"目录不可读：{path}（{reason}）"
    names: list[str] = []
    for entry in entries:
        try:
            if entry.name.startswith(".") or not entry.is_dir():
                continue
        except OSError:
            continue
        names.append(entry.name)
    names.sort()
    return names, None


def list_dir_names(path: Path) -> list[str]:
    """列出目录下一级非隐藏子目录名（排序）；读取失败时返回空列表。"""
    return _read_dirs(path)[0]


def roots_payload(roots: Sequence[Path]) -> dict:
    """构造 ``/api/fs/roots`` 的响应体，附带每个根目录的可用状态。"""
    entries = []
    for root in roots:
        dirs, error = _read_dirs(root)
        entries.append(
            {
                "path": str(root),
                "name": root.name or str(root),
                "dirs": dirs,
                "exists": root.exists(),
                "readable": error is None,
                "error": error,
            }
        )
    return {
        "separator": os.pathsep,
        "roots": entries,
    }


def list_payload(path_str: str, roots: Sequence[Path]) -> dict:
    """构造 ``/api/fs/list`` 的响应体；不存在或非目录时抛出 ``FileNotFoundError``。"""
    resolved = resolve_allowed(path_str, roots)
    if not resolved.exists() or not resolved.is_dir():
        raise FileNotFoundError(f"目录不存在：{path_str}")
    dirs, error = _read_dirs(resolved)
    if error is not None:
        raise PermissionError(error)
    parent = resolved.parent
    has_parent = resolved != parent and any(
        parent == root.resolve() or root.resolve() in parent.parents for root in roots
    )
    return {
        "path": str(resolved),
        "parent": str(parent) if has_parent else None,
        "dirs": dirs,
    }
