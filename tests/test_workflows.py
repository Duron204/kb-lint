"""CI / 发布工作流结构校验（触发、矩阵、步骤顺序、权限与 Docker 发布目标）。"""

from __future__ import annotations

import re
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
    assert {"python", "web", "docker"} <= set(ci["jobs"])
    assert "package" not in ci["jobs"]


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


def test_ci_docker_job_tests_one_click_deployment():
    docker = _load(CI)["jobs"]["docker"]
    runs = "\n".join(_runs(docker))
    assert "docker compose config --quiet" in runs
    assert "docker compose --profile ollama config --quiet" in runs
    assert "docker compose up -d --build --wait" in runs
    assert "http://127.0.0.1:8000/api/health" in runs
    assert "/api/fs/roots" in runs
    assert "mkdir -p out && chmod a+rwx out" in runs
    assert "docker compose run --rm kblint version" in runs
    assert "docker compose run --rm kblint check" in runs
    assert "/demo/dirty-kb" in runs
    assert "test -s out/kblint-report.html" in runs
    assert "docker compose down -v" in runs
    assert "docker compose logs" in runs
    assert "uv build" not in runs
    assert "wheel" not in runs.lower()
    assert "pypi" not in runs.lower()
    uses = [str(s.get("uses", "")) for s in docker["steps"]]
    assert any(u.startswith("actions/checkout@v4") for u in uses)
    failure_steps = [s for s in docker["steps"] if "failure()" in str(s.get("if", ""))]
    assert failure_steps
    always_steps = [s for s in docker["steps"] if "always()" in str(s.get("if", ""))]
    assert always_steps


def test_release_trigger_is_version_tags():
    triggers = _triggers(_load(RELEASE))
    assert triggers["push"]["tags"] == ["v*"]
    assert "branches" not in triggers["push"]


def test_release_is_docker_only():
    release = _load(RELEASE)
    jobs = release["jobs"]
    assert set(jobs) == {"verify", "docker"}
    verify = jobs["verify"]
    verify_runs = "\n".join(_runs(verify))
    for token in ("ruff check", "pytest", "npm run type-check", "npm run test", "npm run build"):
        assert token in verify_runs, token
    assert "scripts/check_release_version.py --tag" in verify_runs
    assert "github.ref_name" in verify_runs
    docker = jobs["docker"]
    assert docker["needs"] == "verify"
    assert docker["permissions"]["packages"] == "write"
    assert docker["permissions"]["contents"] == "read"
    uses = [str(s.get("uses", "")) for s in docker["steps"]]
    assert any(u.startswith("actions/checkout@v4") for u in uses)
    assert any(u.startswith("docker/setup-qemu-action") for u in uses)
    assert any(u.startswith("docker/login-action") for u in uses)
    assert sum(u.startswith("docker/build-push-action") for u in uses) >= 2
    meta_step = next(
        s for s in docker["steps"] if (s.get("uses") or "").startswith("docker/metadata-action")
    )
    assert meta_step["with"]["images"] == "ghcr.io/duron204/kb-lint"
    assert "type=raw,value=latest" not in meta_step["with"]["tags"]
    assert "type=semver,pattern={{version}}" in meta_step["with"]["tags"]
    assert "latest=auto" in meta_step["with"]["flavor"]
    docker_runs = "\n".join(_runs(docker))
    assert "Smoke test image" in docker_runs or "kblint-smoke" in docker_runs
    assert "kb-lint:smoke" in docker_runs and "check --source /demo/dirty-kb" in docker_runs
    assert "kblint-smoke-out:/out" in docker_runs
    assert 'test -s "$RUNNER_TEMP/kblint-smoke-out/kblint-report.html"' in docker_runs
    assert "门禁结论" in docker_runs
    push_steps = [
        s
        for s in docker["steps"]
        if (s.get("uses") or "").startswith("docker/build-push-action")
        and s.get("with", {}).get("push") is True
    ]
    assert len(push_steps) == 1
    push_step = push_steps[0]
    assert push_step["with"]["platforms"] == "linux/amd64,linux/arm64"
    text = RELEASE.read_text(encoding="utf-8").lower()
    for forbidden in ("pypi", "wheel", "gh release create", "uv build", "twine"):
        assert forbidden not in text, forbidden


def test_release_version_consistent_and_old_distribution_removed():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE).group(1)
    init = (ROOT / "src" / "kblint" / "__init__.py").read_text(encoding="utf-8")
    assert f'__version__ = "{version}"' in init
    web_pkg = (ROOT / "web" / "package.json").read_text(encoding="utf-8")
    assert f'"version": "{version}"' in web_pkg
    assert not (ROOT / "action.yml").exists()
    assert not (ROOT / "examples" / "workflows").exists()
    assert not (ROOT / "docs" / "launch").exists()
    assert not (ROOT / "tests" / "test_action_yaml.py").exists()
