"""Structural tests for the Docker deployment files."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_dockerfile_multistage_nonroot_healthcheck():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    lines = text.splitlines()

    from_lines = [line for line in lines if line.strip().upper().startswith("FROM ")]
    assert len(from_lines) >= 3
    assert "node:22-alpine" in text
    assert "python:3.12-slim" in text
    for stage in ("AS web", "AS builder", "AS runtime"):
        assert stage in text

    user_lines = [line.strip() for line in lines if line.strip().upper().startswith("USER ")]
    assert "USER kblint" in text
    assert user_lines and user_lines[-1].split()[-1].lower() == "kblint"

    assert "npm ci" in text
    assert "npm run build" in text
    assert "HEALTHCHECK" in text
    assert "/api/health" in text
    for token in ("kblint", "serve", "0.0.0.0", "8000"):
        assert token in text
    assert 'CMD ["kblint", "serve", "--host", "0.0.0.0", "--port", "8000"]' in text
    assert "pip install" in text
    assert ("/dist/kblint-" in text and ".whl" in text) or "pip install /dist/" in text


def test_compose_services_volumes_and_env():
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = data["services"]
    assert "kblint" in services
    assert "ollama" in services

    kblint = services["kblint"]
    assert kblint["image"] == "ghcr.io/duron204/kb-lint:latest"
    assert kblint["build"] == "."
    assert kblint["restart"] == "unless-stopped"
    assert "127.0.0.1:8000:8000" in kblint["ports"]
    assert kblint["environment"]["KBLINT_ALLOWED_ROOTS"] == "/data/docs"
    assert (
        kblint["environment"]["OLLAMA_BASE_URL"]
        == "${OLLAMA_BASE_URL:-http://host.docker.internal:11434}"
    )
    assert "./docs:/data/docs:ro" in kblint["volumes"]
    assert "kblint-data:/home/kblint/.kblint" in kblint["volumes"]
    assert "host.docker.internal:host-gateway" in kblint["extra_hosts"]

    ollama = services["ollama"]
    assert ollama["profiles"] == ["ollama"]
    assert "ollama:/root/.ollama" in ollama["volumes"]

    assert "kblint-data" in data["volumes"]
    assert "ollama" in data["volumes"]


def test_dockerignore_excludes_dev_noise():
    lines = {
        line.strip()
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for pattern in (".git", ".venv", "web/node_modules", "node_modules", ".pytest_cache", "tests"):
        assert pattern in lines
    assert "src/kblint/server/static" in lines
