"""CI / 发布工作流结构校验（触发、矩阵、步骤顺序、权限与发布目标）。"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
RELEASE = ROOT / ".github" / "workflows" / "release.yml"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    # PyYAML 把未加引号的 on 解析成布尔 True
    return workflow["on"] if "on" in workflow else workflow[True]


def _runs(job: dict) -> list[str]:
    return [str(step.get("run", "")) for step in job.get("steps", []) if step.get("run")]


def test_ci_triggers_and_jobs():
    ci = _load(CI)
    triggers = _triggers(ci)
    assert "push" in triggers and "pull_request" in triggers
    assert triggers["push"]["branches"] == ["main"]
    assert ci["permissions"] == {"contents": "read"}
    assert {"python", "web", "package"} <= set(ci["jobs"])


def test_ci_python_matrix_and_commands():
    jobs = _load(CI)["jobs"]
    python_job = jobs["python"]
    assert python_job["strategy"]["fail-fast"] is False
    assert python_job["strategy"]["matrix"]["python-version"] == ["3.11", "3.12"]
    runs = "\n".join(_runs(python_job))
    assert "ruff check" in runs and "pytest" in runs
    assert 'pip install -e ".[dev]"' in runs
    assert "actions/setup-python@v5" in [s.get("uses") for s in python_job["steps"]]


def test_ci_web_job():
    web = _load(CI)["jobs"]["web"]
    dirs = {s.get("working-directory") for s in web["steps"] if s.get("working-directory")}
    assert dirs == {"web"}
    runs = [r.strip() for r in _runs(web)]
    assert any(r.startswith("npm ci") for r in runs)
    assert any("npm run type-check" in r for r in runs)
    assert any("npm run test" in r for r in runs)
    assert any("npm run build" in r for r in runs)


def test_ci_package_builds_frontend_before_wheel_and_checks_static():
    pkg = _load(CI)["jobs"]["package"]
    runs = _runs(pkg)
    build_idx = next(i for i, r in enumerate(runs) if "npm run build" in r)
    wheel_idx = next(i for i, r in enumerate(runs) if "uv build --wheel" in r)
    assert build_idx < wheel_idx
    wheel_check = "\n".join(runs[wheel_idx:])
    assert "kblint/server/static/index.html" in wheel_check
    assert "zipfile" in wheel_check
    uses = [s.get("uses") for s in pkg["steps"]]
    assert any(u and u.startswith("astral-sh/setup-uv") for u in uses)
    smoke_step = next(
        s for s in pkg["steps"] if s.get("name") == "Smoke-test installed wheel"
    )
    assert "kblint --help" in smoke_step["run"]


def test_release_trigger_is_version_tags():
    triggers = _triggers(_load(RELEASE))
    assert triggers["push"]["tags"] == ["v*"]
    assert "branches" not in triggers["push"]


def test_release_jobs_and_build_order():
    release = _load(RELEASE)
    jobs = release["jobs"]
    assert {"build", "publish-pypi", "docker", "github-release"} <= set(jobs)
    build_runs = _runs(jobs["build"])
    assert any("npm run build" in r for r in build_runs)
    assert any("uv build --wheel" in r for r in build_runs)
    assert next(i for i, r in enumerate(build_runs) if "npm run build" in r) < next(
        i for i, r in enumerate(build_runs) if "uv build --wheel" in r
    )
    assert any("kblint/server/static/index.html" in r for r in build_runs)
    build_text = "\n".join(
        str(step.get("run", "")) for step in jobs["build"]["steps"] if step.get("run")
    )
    assert 'assert not list(dist.glob("*.tar.gz"))' in build_text
    assert jobs["publish-pypi"]["needs"] == "build"
    assert jobs["publish-pypi"]["if"] == "${{ vars.PUBLISH_PYPI == 'true' }}"
    assert jobs["publish-pypi"]["environment"] == "pypi"
    assert jobs["publish-pypi"]["permissions"]["id-token"] == "write"
    publish_uses = [s.get("uses") for s in jobs["publish-pypi"]["steps"]]
    assert any(u and u.startswith("pypa/gh-action-pypi-publish") for u in publish_uses)


def test_release_version_consistent_across_files():
    import re

    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE).group(1)
    init = (ROOT / "src" / "kblint" / "__init__.py").read_text(encoding="utf-8")
    assert f'__version__ = "{version}"' in init
    action = _load(ROOT / "action.yml")
    runs = "\n".join(
        str(step.get("run", "")) for step in action["runs"]["steps"]
    )
    assert (
        f"/releases/download/v{version}/kblint-{version}-py3-none-any.whl" in runs
    )
    example = _load(ROOT / "examples" / "workflows" / "kblint.yml")
    uses = [str(step.get("uses", "")) for step in example["jobs"]["kblint"]["steps"]]
    assert f"Duron204/kb-lint@v{version}" in uses
    assert (ROOT / "docs" / "launch" / f"release-notes-v{version}.md").is_file()


def test_release_docker_and_github_release():
    jobs = _load(RELEASE)["jobs"]
    docker = jobs["docker"]
    assert docker["permissions"]["packages"] == "write"
    uses = [s.get("uses") for s in docker["steps"]]
    assert any(u and u.startswith("docker/login-action") for u in uses)
    assert any(u and u.startswith("docker/build-push-action") for u in uses)
    meta_step = next(
        s for s in docker["steps"] if (s.get("uses") or "").startswith("docker/metadata-action")
    )
    assert meta_step["with"]["images"] == "ghcr.io/duron204/kb-lint"
    assert "type=raw,value=latest" in meta_step["with"]["tags"]
    push_step = next(
        s
        for s in docker["steps"]
        if (s.get("uses") or "").startswith("docker/build-push-action")
    )
    assert push_step["with"]["push"] is True
    release_runs = "\n".join(_runs(jobs["github-release"]))
    assert "gh release create" in release_runs
    assert '--notes-file "docs/launch/release-notes-${GITHUB_REF_NAME}.md"' in release_runs
    uses = [s.get("uses") for s in jobs["github-release"]["steps"]]
    assert any(u and u.startswith("actions/checkout") for u in uses)
    assert jobs["github-release"]["permissions"]["contents"] == "write"
    assert set(jobs["github-release"]["needs"]) == {"docker"}
