"""README、截图与实测数据一致性校验。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import render_metrics


def _readme() -> str:
    return (ROOT / "README.md").read_text(encoding="utf-8")


def test_first_screen_has_docker_one_liner_and_screenshot():
    head = "\n".join(_readme().splitlines()[:45])
    assert "docker compose up -d" in head
    assert "docs/images/console-run-detail.png" in head


def test_required_sections_and_facts():
    text = _readme()
    for heading in ("## 30 秒体验", "## 它检查什么", "## 安装", "## 命令行",
                    "## 配置", "## Web 控制台", "## 判官", "## GitHub Action",
                    "## 实测数据", "## 与同类工具对比", "## 隐私与安全",
                    "## 需求验证与内测", "## English", "## License"):
        assert heading in text, heading
    for needle in ("KBLINT_HOME", "KBLINT_ALLOWED_ROOTS", "OLLAMA_HOST=0.0.0.0",
                   "pipx install kblint", "kblint.example.yaml",
                   "请勿公开上传", "qwen3:4b", "qwen3:8b",
                   "docker compose --profile ollama up -d",
                   "OLLAMA_BASE_URL=http://ollama:11434"):
        assert needle in text, needle


def test_competitor_table():
    text = _readme()
    for name in ("rag-index-audit", "doclint", "ragas", "deepeval"):
        assert name in text


def test_screenshots_exist_and_are_png():
    for name in ("console-new-run.png", "console-run-detail.png", "console-history.png"):
        path = ROOT / "docs" / "images" / name
        data = path.read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n", name
        assert len(data) > 10_000, name
        assert f"docs/images/{name}" in _readme()


def test_metrics_block_in_sync():
    text = _readme()
    start = text.index("<!-- metrics:start -->") + len("<!-- metrics:start -->")
    end = text.index("<!-- metrics:end -->")
    block = text[start:end].strip("\n")
    expected = render_metrics.render_metrics(ROOT / "eval" / "results").strip("\n")
    assert block == expected


def test_english_section_has_sentence():
    text = _readme()
    english = text.split("## English", 1)[1].split("## ", 1)[0]
    assert any(len(line.strip()) > 40 and line.strip().isascii() for line in english.splitlines())
