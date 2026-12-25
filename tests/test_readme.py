"""README、截图与实测数据一致性校验（Docker-only 版本）。"""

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
    for heading in (
        "## 30 秒体验", "## 它检查什么", "## 部署与数据", "## 容器内命令行",
        "## 配置", "## Web 控制台", "## 判官（本地 Ollama）", "## 实测数据",
        "## 与同类工具对比", "## 隐私与安全", "## 常见问题与故障排查",
        "## 开发与测试", "## English", "## License",
    ):
        assert heading in text, heading
    for needle in (
        "KBLINT_HOME", "KBLINT_ALLOWED_ROOTS", "KBLINT_PORT", "KBLINT_DOCS_DIR",
        "KBLINT_UID", ".env.example", "OLLAMA_HOST=0.0.0.0",
        "kblint.example.yaml", "请勿公开上传", "qwen3:4b", "qwen3:8b",
        "docker compose --profile ollama up -d",
        "OLLAMA_BASE_URL=http://ollama:11434",
        "docker compose run --rm kblint", "docker compose exec kblint kblint",
        "MSYS_NO_PATHCONV=1", "/demo/dirty-kb", "./kb", "./out",
        "KBLINT_ALLOWED_ROOTS: /data/a:/data/b", "host.docker.internal",
        "--allow-empty", "fail_on_empty", "docker compose down -v",
        "KBLINT_ALLOWED_HOSTS", "KBLINT_TAG=0.2.0", "不带 `v` 前缀",
        "docs/ROADMAP.md", "kblint-data-backup.tgz", "备份与恢复",
    ):
        assert needle in text, needle
    assert "KBLINT_TAG=v0.2.0" not in text
    assert "KBLINT_UID=$(id -u)" not in text
    for forbidden in ("pipx", "GitHub Action", "Marketplace", "PyPI", "wheel"):
        assert forbidden not in text, forbidden


def test_roadmap_document_exists():
    roadmap = (ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
    for heading in ("## Now", "## Next", "## Later", "检索评测", "不把 PostgreSQL"):
        assert heading in roadmap, heading


def test_competitor_table():
    text = _readme()
    for name in ("rag-index-audit", "doclint", "ragas", "deepeval"):
        assert name in text, name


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
    assert "docker compose up -d" in english


def test_english_readme_is_docker_only_and_consistent():
    text = (ROOT / "README.en.md").read_text(encoding="utf-8")
    assert "README.md" in text
    for needle in ("docker compose up -d", "/demo/dirty-kb", "./kb", "qwen2.5-coder:7b", "docs/ROADMAP.md"):
        assert needle in text, needle
    for forbidden in ("pipx", "GitHub Action", "Marketplace", "PyPI", "wheel", "docs/launch", "examples/workflows"):
        assert forbidden not in text, forbidden
