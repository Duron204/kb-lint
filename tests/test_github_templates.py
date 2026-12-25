"""GitHub Issue/PR 模板结构校验。"""

from __future__ import annotations

from pathlib import Path

import yaml

from kblint.pipeline import CONFLICT_RULE_ID, PARAPHRASE_RULE_ID
from kblint.rules import ALL_RULES

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"


def _load(name: str) -> dict:
    return yaml.safe_load((TEMPLATES / name).read_text(encoding="utf-8"))


def _all_rule_ids() -> set[str]:
    return {rule.rule_id for rule in ALL_RULES} | {CONFLICT_RULE_ID, PARAPHRASE_RULE_ID}


def test_issue_forms_have_required_keys():
    for name in ("bug_report.yml", "false_positive.yml", "feature_request.yml"):
        form = _load(name)
        assert form["name"] and form["description"]
        assert form["labels"]
        assert isinstance(form["body"], list) and len(form["body"]) >= 2
        ids = [item.get("id") for item in form["body"] if item.get("id")]
        assert len(ids) == len(set(ids)), name
        for item in form["body"]:
            assert item["type"] in {
                "markdown", "input", "textarea", "dropdown", "checkboxes",
            }
            if item["type"] != "markdown":
                assert item.get("attributes", {}).get("label")


def test_false_positive_form_covers_every_rule_id():
    form = _load("false_positive.yml")
    dropdown = next(item for item in form["body"] if item.get("id") == "rule_id")
    options = set(dropdown["attributes"]["options"])
    assert "不确定 / 其他" in options
    missing = _all_rule_ids() - options - {"不确定 / 其他"}
    assert not missing, missing
    text = (TEMPLATES / "false_positive.yml").read_text(encoding="utf-8")
    assert "脱敏" in text


def test_bug_report_has_privacy_checkbox_and_env_fields():
    form = _load("bug_report.yml")
    types = [item["type"] for item in form["body"]]
    assert "checkboxes" in types and "dropdown" in types and "textarea" in types
    text = (TEMPLATES / "bug_report.yml").read_text(encoding="utf-8")
    assert "脱敏" in text
    assert "Docker" in text
    assert "docker compose run" in text
    assert "pipx" not in text


def test_config_and_pr_template():
    config = _load("config.yml")
    assert "blank_issues_enabled" in config
    assert isinstance(config.get("contact_links", []), list)
    pr = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
    for needle in ("pytest", "ruff", "npm run test", "脱敏"):
        assert needle in pr, needle
