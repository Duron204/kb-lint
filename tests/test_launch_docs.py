"""验证状态与发布文档的结构校验。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCH = ROOT / "docs" / "launch"


def _text(name: str) -> str:
    return (LAUNCH / name).read_text(encoding="utf-8")


def test_validation_status():
    text = _text("validation.md")
    for needle in ("验证状态", "早期阶段", "自建合成", "尚未完成", "脱敏", "内测", "Issue"):
        assert needle in text, needle
    # 公开文档不保留待填占位
    for placeholder in ("待填", "C1（"):
        assert placeholder not in text, placeholder


def test_internal_launch_drafts_stay_out_of_repo():
    assert not (LAUNCH / "launch-posts.md").exists()
    assert not (LAUNCH / "release-checklist.md").exists()


def test_release_notes_exist():
    text = _text("release-notes-v0.1.1.md")
    for needle in ("v0.1.1", "Duron204/kb-lint@v0.1.1", "docker compose up -d", "自建合成集"):
        assert needle in text, needle
