"""需求验证与发布文档的结构校验。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCH = ROOT / "docs" / "launch"


def _text(name: str) -> str:
    return (LAUNCH / name).read_text(encoding="utf-8")


def test_validation_template():
    text = _text("validation.md")
    for needle in ("候选人", "原话", "脱敏", "内测", "访谈", "结论"):
        assert needle in text, needle
    assert "3–5" in text or "3-5" in text


def test_launch_posts():
    text = _text("launch-posts.md")
    for needle in ("掘金", "V2EX", "Dify", "docker compose up -d", "自建合成集"):
        assert needle in text, needle


def test_release_checklist():
    text = _text("release-checklist.md")
    for needle in (
        "Duron204/kb-lint", "release.yml", "pypi", "id-token", "trusted publisher",
        "v0.1.1", "ghcr.io/duron204/kb-lint", "50★", "8 周",
        "rag", "knowledge-base", "dify", "qdrant", "evaluation", "quality-gate", "chinese",
        "Marketplace", "PUBLISH_PYPI", "false-positive",
    ):
        assert needle in text, needle
