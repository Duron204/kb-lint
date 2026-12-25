"""发布元数据：LICENSE、pyproject 字段、示例配置与 Dockerfile 一致性。"""

from __future__ import annotations

import tomllib
from pathlib import Path

import yaml

from kblint.cli import SAMPLE_CONFIG
from kblint.config import KblintConfig

ROOT = Path(__file__).resolve().parents[1]


def _project() -> dict:
    with (ROOT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["project"]


def test_license_mit():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License")
    assert "Copyright (c) 2026 Duron204" in text
    assert "Permission is hereby granted, free of charge" in text


def test_pyproject_metadata():
    project = _project()
    assert project["readme"] == "README.md"
    assert project["license"] == "MIT"
    assert project["license-files"] == ["LICENSE"]
    assert project["authors"] == [{"name": "Duron204"}]
    urls = project["urls"]
    assert urls["Homepage"] == "https://github.com/Duron204/kb-lint"
    assert urls["Repository"] == "https://github.com/Duron204/kb-lint"
    assert urls["Issues"] == "https://github.com/Duron204/kb-lint/issues"
    with (ROOT / "pyproject.toml").open("rb") as fh:
        build = tomllib.load(fh)["build-system"]
    assert any(req.startswith("hatchling>=1.27") for req in build["requires"])


def test_readme_exists_for_hatchling():
    readme = ROOT / "README.md"
    assert readme.is_file()
    assert readme.read_text(encoding="utf-8").strip() != ""


def test_example_config_loads_and_matches_init():
    text = (ROOT / "kblint.example.yaml").read_text(encoding="utf-8")
    assert text == SAMPLE_CONFIG
    data = yaml.safe_load(text)
    config = KblintConfig.model_validate(data)
    assert config.source is not None and config.source.type == "files"
    assert {"source", "thresholds", "rules", "max_candidates"} <= set(data)
    assert "# judge:" in text and "model: qwen3:4b" in text


def test_dockerfile_installs_package_with_frontend_static():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY pyproject.toml README.md LICENSE" in dockerfile
    assert "COPY --from=web /app/src/kblint/server/static" in dockerfile
    assert "COPY src/ ./src/" in dockerfile
    install = dockerfile.index("pip install --no-cache-dir .")
    assert dockerfile.index("README.md") < install
    assert dockerfile.index("COPY --from=web") < install
    assert "AS web" in dockerfile and "AS runtime" in dockerfile


def test_hatchling_includes_frontend_static_artifacts():
    # .gitignore 排除了构建出的前端静态目录，hatchling 默认遵循 .gitignore；
    # Docker 内 pip install . 前必须显式声明 artifacts，否则会漏掉前端静态产物。
    with (ROOT / "pyproject.toml").open("rb") as fh:
        data = tomllib.load(fh)
    build_cfg = data.get("tool", {}).get("hatch", {}).get("build", {})
    artifacts = list(build_cfg.get("artifacts", []))
    artifacts += list(build_cfg.get("targets", {}).get("wheel", {}).get("artifacts", []))
    assert "src/kblint/server/static/**" in artifacts
