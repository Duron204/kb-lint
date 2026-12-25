# KB Lint

[简体中文](README.md) | English

[![CI](https://github.com/Duron204/kb-lint/actions/workflows/ci.yml/badge.svg)](https://github.com/Duron204/kb-lint/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/GHCR-ghcr.io%2Fduron204%2Fkb--lint-blue?logo=docker&logoColor=white)](https://github.com/Duron204/kb-lint/pkgs/container/kb-lint)

**A local-first quality checker and CI gate for RAG knowledge bases.** KB Lint scans the knowledge base itself before launch or during iteration, finds duplicates, stale content, broken tables and headings, encoding noise, missing metadata, leaked sensitive data, and numeric or date contradictions, then produces a 0–100 health score, a Chinese-language HTML report, JSON, SARIF and an actionable fix queue. Base checks are deterministic rules: no LLM and no cloud API needed. A local Ollama judge is optional.

KB Lint is built for Chinese-language knowledge bases: the report, fix queue, CLI output and Web console UI are in Chinese; this README and `eval/README.md` are in English.

![Health check report console](docs/images/console-run-detail.png)

## Why: 800 or 1500 CNY per night?

`examples/dirty-kb/` contains two versions of the same travel reimbursement policy:

- `差旅报销制度-2024.md` — *Travel Reimbursement Policy (2024)*: accommodation cap **800 CNY per night**, reimbursement within **15 working days**.
- `差旅报销制度-2025.md` — *Travel Reimbursement Policy (2025)*: accommodation cap **1500 CNY per night**, reimbursement within **30 days**, effective `2025-02-01`.

Both files are valid Markdown, yet a RAG assistant can answer 800 CNY one time and 1500 CNY the next, depending on which chunk it retrieves. KB Lint flags the 2024 policy as a coexisting older version (`KB-STA-002`) and extracts the `800 ↔ 1500` pair as a conflict candidate (`KB-CON-001`) for review.

## What it checks

7 categories, 25 rule IDs: 23 deterministic rules plus `KB-DUP-004` (paraphrase duplicates confirmed by the judge) and `KB-CON-001` (held for judgment). Every rule has a stable ID that can be disabled or have its severity overridden via `disable` / `severity`.

| Category | Rule IDs and default severity | What it finds | Fix action |
| --- | --- | --- | --- |
| Duplicate (`duplicate`) | `KB-DUP-001` exact duplicate chunks (major), `KB-DUP-002` near-duplicate chunks (major), `KB-DUP-003` duplicate / near-duplicate documents (major), `KB-DUP-004` paraphrase duplicates (judge-confirmed, major) | Identical normalized chunks, near-duplicate chunk pairs above the 2-gram Jaccard threshold, whole duplicate or near-duplicate documents; with the judge, "same information, different wording" is flagged as `KB-DUP-004` | `delete` (unconfirmed paraphrase: `review`) |
| Stale (`stale`) | `KB-STA-001` too old (major, 365 days), `KB-STA-002` multiple versions coexist (major), `KB-STA-003` expired (major), `KB-STA-004` superseded but still present (major), `KB-STA-005` draft / withdrawn / archived (major), `KB-STA-006` review overdue (minor), `KB-STA-007` not yet effective (major) | Outdated `date`, multiple versions of one document family, expired `expires` / `valid_until`, non-empty `superseded_by`, draft / withdrawn / archived status, overdue `review_by`, future `effective` date | `delete` / `re-ingest` / `review` |
| Chunking breakage (`chunking`) | `KB-CHK-001` split table (major), `KB-CHK-002` orphan heading (minor), `KB-CHK-003` tiny <30 chars (minor) / huge >1500 chars (major), `KB-CHK-004` truncated (ends with comma, enumeration comma, semicolon or colon, major) | Markdown pipe tables cut in the middle, chunks ending in a heading with no body, tiny or huge chunks, mid-sentence truncation; applies to `chunks.jsonl` and the built-in Dify-like splitter output | `re-chunk` |
| Encoding noise (`noise`) | `KB-NOI-001` garbage characters (minor, escalates to major at high ratio), `KB-NOI-002` mojibake strings (major), `KB-NOI-003` repeated boilerplate lines across documents (minor), `KB-NOI-004` mixed full-width / half-width punctuation (minor) | U+FFFD, private-use and control characters, typical UTF-8 misdecoded as Latin-1 / CP1252, repeated headers / footers above threshold, mixed punctuation inside one chunk | `re-ingest` |
| Missing metadata (`metadata`) | `KB-MET-001` missing metadata fields (minor) | Missing `document_id` / `title` / `source` (only fields the connector can provide; configured `required_metadata` fields such as `date` are checked too) | `re-ingest` |
| Sensitive information (`sensitive`) | `KB-SEN-001` national ID (critical), `KB-SEN-002` bank card (critical), `KB-SEN-003` mobile phone (major), `KB-SEN-004` email (major) | 18-digit Chinese national ID with valid check digit (GB 11643), 16–19-digit bank card passing Luhn, mainland mobile numbers, email addresses; **sensitive values are redacted in reports and exports** (e.g. `138****1234`) | `review` |
| Conflict candidates (`conflict`) | `KB-CON-001` numeric or date conflict (major and unverified in deterministic mode; confirmation makes money / date conflicts critical, others major) | Pairs of same-template statements with different values clustered as candidates and sent to the judge for `conflict` / `consistent` / `unclear` | `review` |

**Confirmed vs. unverified:** deterministic hits are `confirmed`; conflict candidates stay `unverified` and are never silently dropped. With the judge enabled, only `conflict` promotes a candidate; `consistent` dismisses it; `unclear`, failed calls, or candidates beyond `--judge-max-pairs` remain unverified. Unverified issues use a light weight (1 point each, capped at 10) and only trigger the gate with `--fail-on-unverified`.

## 30-second quick start

Requires Docker Desktop (Windows / macOS) or Docker Engine + Compose v2. No Python or Node installation needed:

```bash
docker compose up -d
# Open http://localhost:8000 → New check → "Fill in demo dirty-kb" → Start check
```

`examples/dirty-kb` is mounted read-only at `/demo/dirty-kb` inside the container, independent of your own knowledge base; the console detects it and offers a "fill in demo" button on the New check page.

![New check](docs/images/console-new-run.png)

`docker-compose.yml` mounts host `./kb` read-only at `/data/docs` (`${KBLINT_DOCS_DIR:-./kb}:/data/docs:ro`) and sets `KBLINT_ALLOWED_ROOTS=${KBLINT_ALLOWED_ROOTS:-/data/docs:/demo}`, so the Web console can only see those two directories. The port binds to `127.0.0.1:${KBLINT_PORT:-8000}:8000` (localhost only).

Put your own `.md` / `.txt` documents or `chunks.jsonl` in `./kb/` (gitignored by default), or copy `.env.example` to `.env` and adjust settings:

```bash
cp .env.example .env
# Edit .env: KBLINT_PORT=8080, KBLINT_DOCS_DIR=/path/to/my-kb, KBLINT_UID/KBLINT_GID, ...
docker compose up -d --wait
```

To mount multiple container directories, add them under `volumes` and set `KBLINT_ALLOWED_ROOTS` to container paths separated by `:` (Linux container syntax regardless of host OS).

## Deploy and data

| Host | Container | Purpose |
| --- | --- | --- |
| `./kb/` (override with `KBLINT_DOCS_DIR`) | `/data/docs` (read-only) | Your knowledge base: `.md` / `.txt` or `chunks.jsonl`; gitignored by default |
| `./examples/dirty-kb/` | `/demo/dirty-kb` (read-only) | Built-in demo knowledge base |
| `./out/` (override with `KBLINT_OUT_DIR`) | `/out` | Default workdir and report output for the CLI inside the container |
| volume `kblint-data` | `/home/kblint/.kblint` | Web run history, SQLite index and judge cache (`KBLINT_HOME`) |
| volume `ollama` | `/root/.ollama` | Container Ollama models, only with `--profile ollama` |

Key environment variables (see `.env.example`):

- `KBLINT_PORT` (default `8000`), `KBLINT_TAG` (default `latest`; GHCR version tags have **no `v` prefix**, e.g. `0.2.0`), `KBLINT_DOCS_DIR` (default `./kb`), `KBLINT_OUT_DIR` (default `./out`).
- `KBLINT_UID` / `KBLINT_GID` (default `1000`): on Linux, if `./out` or data volumes have permission issues, fill in numeric values from `id -u` / `id -g` and rebuild (`.env` does not expand `$(...)`).
- `KBLINT_ALLOWED_ROOTS` (default `/data/docs:/demo`), `KBLINT_ALLOWED_HOSTS` (default `localhost,127.0.0.1,::1`; add your domain when behind a reverse proxy).
- `OLLAMA_BASE_URL` (default `http://host.docker.internal:11434`), `DIFY_API_KEY` (optional).

Update, pin and roll back:

```bash
docker compose pull && docker compose up -d --no-build --wait   # upgrade to the latest published image
# Put KBLINT_TAG=0.2.0 (no v prefix) in .env, then pull/up to pin a version or roll back
```

Backup and restore the `kblint-data` volume with a temporary `alpine` container (`tar` archive); see the Chinese README section “备份与恢复” for exact commands. `docker compose down` stops services and keeps volumes; `docker compose down -v` deletes them.

## CLI inside the container

The CLI is used inside the container (no host Python installation is required):

```bash
docker compose run --rm kblint version
docker compose run --rm kblint check --source /demo/dirty-kb --fail-on never \
  --out /out/report.html --json /out/report.json --fix-queue /out/fix-queue.md
docker compose exec kblint kblint check --help
```

On Windows Git Bash (MSYS), prefix commands that pass container paths with `MSYS_NO_PATHCONV=1` so `/data/docs` and `/out/...` are not rewritten as host paths.

Main `check` options: `--source` (local directory / `chunks.jsonl`, `dify`, `qdrant`), `--judge ollama:<model>` / `--no-judge`, `--out` / `--json` / `--fix-queue` / `--sarif`, `--fail-under`, `--fail-on critical|major|minor|never`, `--fail-on-unverified`, `--max-candidates`, `--judge-max-pairs`, `--allow-empty`, `--config`.

Exit codes: `0` pass; `1` gate failed (confirmed issue at or above `--fail-on`, score below `--fail-under`, unverified issues with `--fail-on-unverified`, or empty source when `fail_on_empty` is enabled); `2` config / connector / judge error (including all judge calls failing).

Configuration can be placed in `kblint.yaml` (copy `kblint.example.yaml` or run `kblint init` inside the container and mount it). Sections: `source`, `judge` (optional; `provider: ollama`, `model`, `base_url`, `max_pairs`), `thresholds` (`fail_under`, `fail_on`, `fail_on_unverified`, `fail_on_empty`), `rules`, `max_candidates`, `disable`, `severity`. Unknown fields are configuration errors.

## Web console

Open `http://localhost:8000` after `docker compose up -d --wait`. Three pages:

- **New check**: choose local files / Dify / Qdrant, test connection, pick a root from `KBLINT_ALLOWED_ROOTS` and a relative path, choose a judge model or none, set thresholds and advanced options.
- **Run & report** (`/runs/:id`): live progress while running, then health score, category scores, gate conclusion and reasons, filterable issue list, snippets, fix queue and HTML / JSON / Markdown export.
- **History**: all runs, filter by source, health-score trend chart (ECharts), delete completed runs.

API endpoints: `/api/health`, `/api/runs`, `/api/runs/{id}`, `/api/runs/{id}/export?format=html|json|md`, `/api/fs/roots`, `/api/fs/list`, `/api/judge/status`, `/api/sources/test`.

`kblint serve` listens on `127.0.0.1` by default and Compose binds `127.0.0.1` only. There is **no login or authentication** — do not expose it to the public internet. The server validates `Host` against `KBLINT_ALLOWED_HOSTS` and rejects cross-origin write requests via `Origin` checks; local directory access is limited by `KBLINT_ALLOWED_ROOTS` with real-path prefix checks.

## Judge (optional, local Ollama)

Deterministic rules shortlist candidates; a small local model reviews only those candidates:

```bash
ollama pull qwen3:4b        # on the host (or: docker compose exec ollama ollama pull qwen3:4b)
docker compose run --rm kblint check --source /data/docs --judge ollama:qwen3:4b
```

- Default model: `qwen3:4b`; try `qwen3:8b` with 8 GB VRAM. Use a chat model (`qwen3:4b`, `qwen2.5-coder:7b`, ...); embedding models such as `bge-m3` cannot judge and are filtered out in the Web dropdown.
- URL precedence: `--judge-base-url` > config `judge.base_url` > `OLLAMA_BASE_URL` > `http://localhost:11434`.
- The judge reviews conflict / consistent (`KB-CON-001`), paraphrase duplicates (`KB-DUP-004`), and multi-version review suggestions (`KB-STA-002`). Requests use `format=json` and `temperature=0`; prompt inputs and returned `reason` / `suggestion` are redacted, and results are cached in `$KBLINT_HOME/cache.json` (Web) or `.kblint/cache.json` (CLI) by hash of model + prompt version + kind + both chunk texts.
- If `check_ready()` fails (Ollama unreachable or model missing), exit code is 2 with `ollama pull <model>`. A single failed pair is retried once and stays unverified; if every call fails, the report is written but exit code is 2. `--max-candidates` caps listed candidate pairs; `--judge-max-pairs` caps judge calls (shared with stale review) and counts stale calls separately in `judge_meta.stale_judged` / `stale_failed`.
- Connecting Docker to Ollama: reuse host Ollama via `host.docker.internal` (on Linux set `OLLAMA_HOST=0.0.0.0` and restart Ollama; only on trusted networks), or use the container profile:

  ```bash
  # In .env: OLLAMA_BASE_URL=http://ollama:11434
  docker compose --profile ollama up -d --wait
  docker compose exec ollama ollama pull qwen3:4b
  ```

## Benchmark summary

> **Self-built synthetic goldset — not a third-party benchmark.** All figures are measured on this project's own synthetic datasets (`eval/goldset`, `eval/pairs`). Methodology, metric definitions and limitations are in [eval/README.md](eval/README.md).

### Deterministic rules (precision / recall)

| Run | Issues | Defects | Precision | Recall |
| --- | ---: | ---: | ---: | ---: |
| dirty / documents | 92 | 92 | 1.000 | 1.000 |
| dirty / chunks.jsonl | 12 | 12 | 1.000 | 1.000 |
| dirty / Dify-like splitter | 3 | 3 | 1.000 | 1.000 |
| mixed / documents | 10 | 11 | 1.000 | 1.000 |
| clean / documents | 0 | 0 | 1.000 | 1.000 |

`dirty / documents` by category: duplicate 14/14, stale 12/12, noise 36/36, metadata 10/10, sensitive 10/10, conflict 10/10 — precision and recall 1.000 for every category.

### Judge (local Ollama)

| Model | Pairs | Accuracy | Precision | Recall | Unclear | Failed | Time (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| qwen2.5-coder:7b | 120 | 0.400 | 0.821 | 0.533 | 37 | 0 | 430.6 |

Measured with the locally available `qwen2.5-coder:7b` (the default `qwen3:4b` / `qwen3:8b` were not installed on the test machine). The `conflict` subset scored accuracy 0.767 / recall 1.000, while the `paraphrase` subset produced many `unclear` verdicts (accuracy 0.033, 29/60 unclear). A code model is a poor paraphrase judge; rerun with a chat model for representative numbers.

### Scale evaluation (200 documents / 1000 chunks, base date 2026-12-22)

| Mode | Time (s) | Health score | Confirmed | Unverified | Judge calls | Peak VRAM (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No judge | 2.0 | 86 | 9 | 5 | — | — |

The judge-enabled scale run has not been completed on this machine yet; reproduce with `python eval/run_scale_eval.py --judge-model qwen2.5-coder:7b`.

### Reproduce

```bash
python eval/run_rules_eval.py
python eval/run_judge_eval.py --models qwen2.5-coder:7b
python eval/run_scale_eval.py
python eval/render_metrics.py --update README.md
```

Limitations: template-generated Chinese synthetic data, single-author labels, thresholds tuned on the synthetic set, no real Dify / Qdrant exports or PDF / Word corruption, and single-machine timing. Real-world precision / recall may be noticeably lower than 1.000.

## Comparison with similar tools

| Tool | Focus | Language | Judge | Connectors | Chunking breakage | Fix queue | Web / Docker | CI gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **KB Lint** | RAG knowledge-base content audit + CI gate | Chinese documents / reports | Local Ollama reviews conflicts, paraphrase duplicates and versions | Local directory / `chunks.jsonl`, Dify, Qdrant | Yes (`KB-CHK-001`–`004`) | Yes | Web console + one-command Docker Compose | Container CLI + SARIF + exit-code gate |
| [sumankrsh/rag-index-audit](https://github.com/sumankrsh/rag-index-audit) | Index audit + scoring + CI gate | English | None (deterministic) | Folder / JSONL | No | No | No | `--fail-on` / `--min-score` + SARIF |
| [karthikcsq/doclint](https://github.com/karthikcsq/doclint) | Conflict / incompleteness / drift (Alpha) | English | Optional LLM | No Dify / Qdrant | No | No | No | CLI-first |
| [ragas](https://github.com/explodinggradients/ragas) | RAG answer-quality evaluation | Mostly English | LLM-as-judge (often cloud) | No KB connectors | Not checked | No | Web dashboard | Evaluates answers, not the KB |
| [deepeval](https://github.com/confident-ai/deepeval) | LLM app evaluation framework | Mostly English | LLM-as-judge / metrics | No KB connectors | Not checked | No | Web / experiment tracking | Evaluates answers, not the KB |

Future directions (retrieval evaluation, configuration comparison, calibrated generation evaluation, evidence-based diagnostics) and explicit non-goals are listed in [docs/ROADMAP.md](docs/ROADMAP.md).

## Privacy & security

- **Reports, exports and the fix queue contain raw knowledge-base snippets** (including context around sensitive values) — **do not upload them publicly**; redact before sharing. The judge cache stores hash keys and redacted `reason` / `suggestion` values, and should not be uploaded either.
- Sensitive-information rules only report high-confidence matches; values are redacted in reports and exports, but surrounding context may still reveal information.
- Data stays local: no cloud API calls; the judge only talks to the local Ollama you configure; no vectors stored and no knowledge base uploaded. `./kb`, `.env` and `./out` are gitignored by default.
- `DIFY_API_KEY` stays in request memory / environment variables; never persisted in the database, logs or reports.
- The Web console has **no authentication**. Compose binds `127.0.0.1` only by default; do not expose it to the public internet. Host / Origin checks mitigate DNS rebinding and cross-site writes; mounted knowledge bases are read-only.

## Development

Backend: `uv venv && uv pip install -e ".[dev]"`, then `pytest -q` and `ruff check src tests eval scripts`. Frontend: `cd web && npm ci && npm run test && npm run type-check && npm run build`. Docker build and smoke tests run in the CI `docker` job.

## License

MIT — see [LICENSE](LICENSE).

---

[简体中文](README.md) | English
