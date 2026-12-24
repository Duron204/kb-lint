"""GitHub Action（action.yml）与示例 workflow 的结构校验。"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
ACTION_PATH = ROOT / "action.yml"
WORKFLOW_PATH = ROOT / "examples" / "workflows" / "kblint.yml"

ALL_INPUTS = {
    "source",
    "path",
    "base-url",
    "dataset-id",
    "url",
    "collection",
    "fail-under",
    "fail-on",
    "fail-on-unverified",
    "config",
    "judge",
    "judge-base-url",
    "sarif",
}

CATEGORY_LABELS = (
    "重复",
    "过期",
    "切块断裂",
    "编码噪声",
    "缺失元数据",
    "敏感信息",
    "矛盾候选",
)


def _load(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _action() -> dict:
    return _load(ACTION_PATH)


def _workflow() -> dict:
    return _load(WORKFLOW_PATH)


def _steps(action: dict) -> list[dict]:
    return action["runs"]["steps"]


def _find_step(steps: list[dict], predicate):
    matches = [step for step in steps if predicate(step)]
    assert matches, "未找到匹配的 step"
    return matches[0]


def _workflow_triggers(workflow: dict) -> set[str]:
    # PyYAML（YAML 1.1）会把未加引号的 on 解析为布尔值 True。
    triggers = workflow["on"] if "on" in workflow else workflow[True]
    if isinstance(triggers, dict):
        return set(triggers)
    if isinstance(triggers, list):
        return set(triggers)
    return {triggers}


def test_action_inputs_and_composite():
    a = _action()
    assert isinstance(a, dict)
    assert a["runs"]["using"] == "composite"
    assert {"source", "fail-under", "fail-on", "fail-on-unverified", "judge", "sarif"} <= set(
        a["inputs"]
    )


def test_example_workflow_valid():
    w = _workflow()
    assert isinstance(w, dict)
    assert "jobs" in w


def test_action_marketplace_metadata():
    a = _action()
    assert a["name"] == "KB Lint"
    assert a["author"] == "Duron204"
    assert a["branding"]["icon"] == "shield"
    assert a["branding"]["color"] == "green"
    assert len(a["description"]) <= 200


def test_action_declares_all_inputs_and_defaults():
    inputs = _action()["inputs"]
    assert ALL_INPUTS <= set(inputs)
    assert inputs["source"]["default"] == "files"
    assert inputs["path"]["default"] == "."
    assert inputs["fail-on"]["default"] == "critical"
    assert str(inputs["fail-on-unverified"]["default"]).lower() == "false"
    assert inputs["judge"]["default"] == ""
    for name in (
        "base-url",
        "dataset-id",
        "url",
        "collection",
        "fail-under",
        "config",
        "judge-base-url",
        "sarif",
    ):
        assert inputs[name]["default"] == ""


def test_action_steps_present():
    steps = _steps(_action())

    setup = _find_step(
        steps, lambda s: str(s.get("uses", "")).startswith("actions/setup-python@v5")
    )
    assert str(setup["with"]["python-version"]) == "3.11"

    install = _find_step(
        steps, lambda s: "pip install" in str(s.get("run", ""))
    )
    assert install.get("shell") == "bash"
    assert (
        "https://github.com/Duron204/kb-lint/releases/download/v0.1.1/"
        "kblint-0.1.1-py3-none-any.whl" in install["run"]
    )

    check = _find_step(steps, lambda s: s.get("id") == "check")
    assert "kblint check" in check["run"]

    summary = _find_step(
        steps, lambda s: "GITHUB_STEP_SUMMARY" in str(s.get("run", ""))
    )
    assert "always()" in str(summary.get("if", ""))

    upload = _find_step(
        steps, lambda s: str(s.get("uses", "")).startswith("actions/upload-artifact@v4")
    )
    assert "always()" in str(upload.get("if", ""))
    assert upload["with"]["name"] == "kblint-report"
    assert upload["with"]["if-no-files-found"] in {"ignore", "warn"}


def test_action_all_run_steps_use_bash():
    run_steps = [step for step in _steps(_action()) if "run" in step]
    assert run_steps
    for step in run_steps:
        assert step.get("shell") == "bash"


def test_action_check_step_env_mapping():
    check = _find_step(_steps(_action()), lambda s: s.get("id") == "check")
    assert check.get("shell") == "bash"
    env = check.get("env")
    assert isinstance(env, dict) and env
    assert "inputs.source" in env.get("INPUT_SOURCE", "")
    assert "inputs.path" in env.get("INPUT_PATH", "")


def test_action_no_direct_input_interpolation_in_run():
    run_steps = [step for step in _steps(_action()) if "run" in step]
    assert run_steps
    for step in run_steps:
        assert "${{ inputs." not in step["run"]


def test_action_qdrant_branch_guards_empty_inputs():
    check = _find_step(_steps(_action()), lambda s: s.get("id") == "check")
    run = check["run"]
    assert '-n "$INPUT_URL"' in run
    assert '-n "$INPUT_COLLECTION"' in run
    assert 'args+=(--url "$INPUT_URL")' in run
    assert 'args+=(--collection "$INPUT_COLLECTION")' in run


def test_action_fail_on_unverified_is_bash32_compatible():
    check = _find_step(_steps(_action()), lambda s: s.get("id") == "check")
    run = check["run"]
    assert ",," not in run
    assert "tr '[:upper:]' '[:lower:]'" in run
    assert "--fail-on-unverified" in run


def test_action_uses_env_mapping_for_all_inputs():
    check = _find_step(_steps(_action()), lambda s: s.get("id") == "check")
    env = check.get("env", {})
    for name in ALL_INPUTS:
        assert any(f"inputs.{name}" in str(value) for value in env.values()), (
            f"缺少 {name} 的 env 映射"
        )


def test_action_summary_mentions_chinese_fields():
    summary = _find_step(
        _steps(_action()), lambda s: "GITHUB_STEP_SUMMARY" in str(s.get("run", ""))
    )
    run = summary["run"]
    for token in ("健康分", "已确认", "待复核"):
        assert token in run
    for label in CATEGORY_LABELS:
        assert label in run
    assert "对候选超出上限未列出" in run
    assert "candidate_pairs_truncated" in run


def test_action_upload_artifact_paths():
    upload = _find_step(
        _steps(_action()),
        lambda s: str(s.get("uses", "")).startswith("actions/upload-artifact@v4"),
    )
    paths = str(upload["with"]["path"])
    for name in ("kblint-report.html", "report.json", "fix-queue.md"):
        assert name in paths
    assert "inputs.sarif" in paths


def test_no_dash_dash_path_anywhere():
    for path in (ACTION_PATH, WORKFLOW_PATH):
        assert "--path" not in path.read_text(encoding="utf-8")


def test_example_workflow_contents():
    w = _workflow()
    assert {"push", "pull_request"} <= _workflow_triggers(w)

    permissions = w.get("permissions", {})
    assert permissions.get("contents") == "read"
    assert permissions.get("security-events") == "write"

    jobs = w["jobs"]
    assert len(jobs) >= 1
    job = next(iter(jobs.values()))
    assert job.get("runs-on") == "ubuntu-latest"
    steps = job["steps"]

    uses = [str(step.get("uses", "")) for step in steps]
    assert any(u.startswith("actions/checkout@v4") for u in uses)
    action = next(
        step for step in steps if str(step.get("uses", "")) == "Duron204/kb-lint@v0.1.1"
    )
    assert action["with"]["path"] == "./docs"
    assert action["with"]["fail-under"] == "80"
    assert action["with"]["fail-on"] == "critical"
    assert action["with"]["sarif"] == "kblint.sarif"
    assert not any("pip install" in str(step.get("run", "")) for step in steps)

    sarif_uploads = [
        step
        for step in steps
        if str(step.get("uses", "")).startswith("github/codeql-action/upload-sarif@v3")
    ]
    assert sarif_uploads
    assert sarif_uploads[0]["with"]["sarif_file"] == "kblint.sarif"
    assert "always()" in str(sarif_uploads[0].get("if", ""))
