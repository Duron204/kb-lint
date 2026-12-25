"""Docker 一键部署文件的结构校验。"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_dockerfile_two_stage_nonroot_healthcheck():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    lines = text.splitlines()

    from_lines = [line for line in lines if line.strip().upper().startswith("FROM ")]
    assert len(from_lines) == 2
    assert "node:22-alpine" in text
    assert "python:3.12-slim" in text
    for stage in ("AS web", "AS runtime"):
        assert stage in text
    assert "AS builder" not in text

    user_lines = [line.strip() for line in lines if line.strip().upper().startswith("USER ")]
    assert "USER kblint" in text
    assert user_lines and user_lines[-1].split()[-1].lower() == "kblint"

    assert "npm ci" in text
    assert "npm run build" in text
    assert "--no-audit --no-fund" in text
    assert "COPY web/package.json web/package-lock.json" in text
    assert "HEALTHCHECK --interval=10s" in text
    assert "/api/health" in text
    assert "ARG KBLINT_UID=1000" in text and "ARG KBLINT_GID=1000" in text
    assert "--uid ${KBLINT_UID} --gid kblint" in text
    assert "chown -R kblint:kblint /home/kblint /out" in text
    assert "WORKDIR /out" in text
    for token in ("kblint", "serve", "0.0.0.0", "8000", "/out"):
        assert token in text
    assert 'ENTRYPOINT ["kblint"]' in text
    assert 'CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]' in text
    assert "pip install --no-cache-dir ." in text
    assert "COPY --from=web /app/src/kblint/server/static" in text


def test_compose_services_volumes_and_env():
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = data["services"]
    assert "kblint" in services
    assert "ollama" in services

    kblint = services["kblint"]
    assert kblint["image"] == "ghcr.io/duron204/kb-lint:${KBLINT_TAG:-latest}"
    assert kblint["build"] == {
        "context": ".",
        "args": {
            "KBLINT_UID": "${KBLINT_UID:-1000}",
            "KBLINT_GID": "${KBLINT_GID:-1000}",
        },
    }
    assert kblint["restart"] == "unless-stopped"
    assert "127.0.0.1:${KBLINT_PORT:-8000}:8000" in kblint["ports"]
    assert (
        kblint["environment"]["KBLINT_ALLOWED_ROOTS"]
        == "${KBLINT_ALLOWED_ROOTS:-/data/docs:/demo}"
    )
    assert (
        kblint["environment"]["OLLAMA_BASE_URL"]
        == "${OLLAMA_BASE_URL:-http://host.docker.internal:11434}"
    )
    assert kblint["environment"]["DIFY_API_KEY"] == "${DIFY_API_KEY:-}"
    assert (
        kblint["environment"]["KBLINT_ALLOWED_HOSTS"]
        == "${KBLINT_ALLOWED_HOSTS:-localhost,127.0.0.1,::1}"
    )
    volumes = kblint["volumes"]
    for volume in (
        "kblint-data:/home/kblint/.kblint",
        "${KBLINT_DOCS_DIR:-./kb}:/data/docs:ro",
        "./examples/dirty-kb:/demo/dirty-kb:ro",
        "${KBLINT_OUT_DIR:-./out}:/out",
    ):
        assert volume in volumes
    assert "host.docker.internal:host-gateway" in kblint["extra_hosts"]
    assert kblint["depends_on"]["ollama"] == {
        "condition": "service_healthy",
        "required": False,
    }

    ollama = services["ollama"]
    assert ollama["profiles"] == ["ollama"]
    assert "ollama:/root/.ollama" in ollama["volumes"]
    assert ollama["healthcheck"]["test"] == ["CMD", "ollama", "list"]

    assert "kblint-data" in data["volumes"]
    assert "ollama" in data["volumes"]


def test_dockerignore_excludes_dev_noise():
    lines = {
        line.strip()
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for pattern in (
        ".git", ".venv", "web/node_modules", "node_modules", ".pytest_cache",
        "tests", "out", "kb", ".env",
    ):
        assert pattern in lines
    assert "src/kblint/server/static" in lines


def test_out_and_kb_directories_are_tracked_and_gitignored():
    for dirname in ("out", "kb"):
        assert (ROOT / dirname / ".gitkeep").is_file()
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "out/*" in gitignore and "!out/.gitkeep" in gitignore
    assert "kb/*" in gitignore and "!kb/.gitkeep" in gitignore
    assert ".env" in gitignore
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name in (
        "KBLINT_PORT", "KBLINT_DOCS_DIR", "KBLINT_OUT_DIR", "KBLINT_TAG",
        "KBLINT_UID", "KBLINT_GID", "OLLAMA_BASE_URL", "DIFY_API_KEY",
        "KBLINT_ALLOWED_HOSTS",
    ):
        assert name in env_example, name
