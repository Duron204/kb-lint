"""校验发布 git tag 与包版本一致，并拒绝非稳定的预发布/非 semver tag。

用法::

    python scripts/check_release_version.py --tag v0.2.0

检查内容：
- tag 必须匹配 ``vX.Y.Z``（仅稳定版本，``v0.2.0-rc.1`` 等预发布 tag 会被拒绝）；
- ``pyproject.toml``、``src/kblint/__init__.py``、``web/package.json`` 与
  ``web/package-lock.json`` 中的版本号必须全部等于 tag 去掉 ``v`` 后的版本。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STABLE_TAG_RE = re.compile(r"^v(\d+\.\d+\.\d+)$")
_INIT_VERSION_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)


class ReleaseVersionError(ValueError):
    """tag 或版本号不一致时抛出的可读错误。"""


def read_project_versions(root: Path = ROOT) -> dict[str, str]:
    """读取各处的版本号，返回 ``{位置: 版本}``；缺失字段时抛出 ReleaseVersionError。"""
    root = Path(root)
    try:
        pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        py_version = str(pyproject["project"]["version"])

        init_text = (root / "src" / "kblint" / "__init__.py").read_text(encoding="utf-8")
        match = _INIT_VERSION_RE.search(init_text)
        if match is None:
            raise ReleaseVersionError("src/kblint/__init__.py 中找不到 __version__")
        init_version = match.group(1)

        package = json.loads((root / "web" / "package.json").read_text(encoding="utf-8"))
        package_version = str(package["version"])

        lock = json.loads((root / "web" / "package-lock.json").read_text(encoding="utf-8"))
        lock_version = str(lock["version"])
        lock_root = lock.get("packages", {}).get("", {})
        lock_package_version = str(lock_root.get("version", ""))
    except (OSError, KeyError, TypeError, ValueError, tomllib.TOMLDecodeError) as exc:
        raise ReleaseVersionError(f"读取版本号失败：{exc}") from exc

    return {
        "pyproject.toml": py_version,
        "src/kblint/__init__.py": init_version,
        "web/package.json": package_version,
        "web/package-lock.json": lock_version,
        "web/package-lock.json packages['']": lock_package_version,
    }


def check_release_tag(tag: str, root: Path = ROOT) -> str:
    """校验 tag 与项目版本一致；成功返回版本号，失败抛出 ReleaseVersionError。"""
    match = STABLE_TAG_RE.fullmatch(tag or "")
    if match is None:
        raise ReleaseVersionError(
            f"发布 tag 必须为稳定的 vX.Y.Z（例如 v0.2.0），当前为：{tag!r}"
        )
    expected = match.group(1)
    versions = read_project_versions(root)
    mismatches = [
        f"{location}={value!r}" for location, value in versions.items() if value != expected
    ]
    if mismatches:
        raise ReleaseVersionError(
            f"tag {tag} 对应的版本应为 {expected}，但以下位置不一致："
            + "，".join(mismatches)
        )
    return expected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验发布 tag 与项目版本一致")
    parser.add_argument("--tag", required=True, help="git tag 名称，例如 v0.2.0")
    parser.add_argument(
        "--root",
        default=str(ROOT),
        help="仓库根目录（默认脚本所在仓库）",
    )
    args = parser.parse_args(argv)
    try:
        version = check_release_tag(args.tag, Path(args.root))
    except ReleaseVersionError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    print(f"发布版本校验通过：{args.tag}（版本 {version}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
