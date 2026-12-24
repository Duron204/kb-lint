# KB Lint

[简体中文](README.md) | English

[![CI](https://github.com/Duron204/kb-lint/actions/workflows/ci.yml/badge.svg)](https://github.com/Duron204/kb-lint/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Duron204/kb-lint?display_name=tag&color=green)](https://github.com/Duron204/kb-lint/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](pyproject.toml)
[![Docker](https://img.shields.io/badge/GHCR-ghcr.io%2Fduron204%2Fkb--lint-blue?logo=docker&logoColor=white)](https://github.com/Duron204/kb-lint/pkgs/container/kb-lint)

**A local-first quality checker and CI gate for RAG knowledge bases.** KB Lint combines 7 categories of deterministic rules with an optional local Ollama judge, and ships a Chinese-language HTML report, JSON, a Markdown fix queue, SARIF, a Web console and one-command Docker. Scan the knowledge base itself before launch or during iteration to find duplicates, stale content, broken tables and headings, encoding noise, missing metadata, leaked sensitive data, and numeric or date contradictions — and get a 0–100 health score with concrete fix actions.

KB Lint is built for Chinese-language knowledge bases: the report, fix queue, CLI output and Web console UI are in Chinese; this README and the repository documentation are in English.

![Health check report console](docs/images/console-run-detail.png)

## Why: 800 or 1500 CNY per night?

Open `examples/dirty-kb/` and you will find two versions of the same travel reimbursement policy sitting side by side:

- `差旅报销制度-2024.md` — *Travel Reimbursement Policy (2024)*, dated `2024-03-01`, version `2024`: the accommodation cap is **800 CNY per night**, and employees must submit reimbursement within **15 working days** after the trip.
- `差旅报销制度-2025.md` — *Travel Reimbursement Policy (2025)*, dated `2025-01-10`, version `2025`, effective `2025-02-01`: the accommodation cap is raised to **1500 CNY per night**, the meal allowance is **100 CNY per person per day**, and employees must submit within **30 days** through the reimbursement system.

Both files are perfectly valid Markdown with clean frontmatter; nothing looks broken. Yet a RAG assistant retrieving from this knowledge base can honestly tell one employee "the cap is 800 CNY/night" and the next "the cap is 1500 CNY/night" — or mix up "15 working days" with "30 days" — depending on which chunk it happens to retrieve. The 2025 policy explicitly says it revises the previous policy, which means the 2024 file should have been retired or marked as superseded. (The same folder also contains a 2026 standards table, `报销标准明细表.md`, effective `2026-01-01`, with per-city-tier and per-level caps such as 1200 / 1500 / 1800 CNY per night for Tier-1 cities at levels P4 / P5 / P6.)

This is the kind of defect that never shows up in retrieval metrics: the text is clean, the chunks are intact, and the answers are still inconsistent. KB Lint scans the knowledge base itself and surfaces exactly these issues — on `examples/dirty-kb`, `KB-STA-002` flags the 2024 policy as coexisting with a newer version in the same document family, and `KB-CON-001` extracts the `800 ↔ 1500` pair as a conflict candidate for review. Run `kblint check --source examples/dirty-kb` and you get a report plus a fix queue telling you what to `delete`, `re-chunk`, `re-ingest` or `review`.

## What it checks

7 categories, 25 rule IDs in total: 23 deterministic rules, plus `KB-DUP-004` (emitted when the judge confirms a paraphrase duplicate) and `KB-CON-001` (held for judgment). Every rule has a stable ID that can be turned off or have its severity overridden with `disable` / `severity`.

| Category | Rule IDs and default severity | What it finds | Fix action |
| --- | --- | --- | --- |
| Duplicate (`duplicate`) | `KB-DUP-001` exact duplicate chunks (major), `KB-DUP-002` near-duplicate chunks (major), `KB-DUP-003` duplicate / near-duplicate documents (major), `KB-DUP-004` paraphrase duplicates (judge-confirmed, major) | Chunks with identical normalized text, near-duplicate chunk pairs at or above the 2-gram Jaccard threshold, whole duplicate or near-duplicate documents; with the judge enabled, "same information, different wording" is also flagged as `KB-DUP-004` | `delete` (unconfirmed paraphrase duplicates: `review`) |
| Stale (`stale`) | `KB-STA-001` document too old (major, default 365 days), `KB-STA-002` multiple versions coexist (major), `KB-STA-003` expired (major), `KB-STA-004` superseded but still present (major), `KB-STA-005` draft / withdrawn / archived (major), `KB-STA-006` review overdue (minor), `KB-STA-007` not yet effective (major) | `date` older than the max age, multiple versions of the same document family coexisting (keep the newest, flag the old), `expires` / `valid_until` already passed, non-empty `superseded_by`, `status` set to draft / withdrawn / archived, `review_by` before today, `effective` after today | `delete` / `re-ingest` / `review` |
| Chunking breakage (`chunking`) | `KB-CHK-001` split table (major), `KB-CHK-002` orphan heading (minor), `KB-CHK-003` chunk too short <30 chars (minor) / too long >1500 chars (major), `KB-CHK-004` truncated (ends with a comma, enumeration comma, semicolon or colon, major) | Markdown pipe tables cut in the middle, chunks ending in a heading with no body, tiny or huge chunks, mid-sentence truncation; applies both to real chunks in `chunks.jsonl` and to the built-in Dify-like splitter output | `re-chunk` |
| Encoding noise (`noise`) | `KB-NOI-001` garbage characters (minor; escalates to major at high ratio), `KB-NOI-002` mojibake strings (major), `KB-NOI-003` repeated headers / footers / boilerplate lines across documents (minor), `KB-NOI-004` mixed full-width and half-width punctuation (minor) | U+FFFD, private-use area and control characters; typical fragments of UTF-8 misdecoded as Latin-1 / CP1252; repeated boilerplate lines above threshold; full-width and half-width punctuation mixed within one chunk | `re-ingest` |
| Missing metadata (`metadata`) | `KB-MET-001` missing metadata fields (minor) | Missing `document_id` / `title` / `source` and similar fields (only fields that the connector can provide are checked; fields configured in `required_metadata`, such as `date`, are checked too) | `re-ingest` |
| Sensitive information (`sensitive`) | `KB-SEN-001` national ID number (critical), `KB-SEN-002` bank card number (critical), `KB-SEN-003` mobile phone number (major), `KB-SEN-004` email address (major) | 18-digit Chinese national ID with a valid check digit (GB 11643), 16–19-digit bank card passing Luhn, mainland mobile numbers, email addresses; **sensitive values are redacted in reports and exports** (e.g. `138****1234`) | `review` |
| Conflict candidates (`conflict`) | `KB-CON-001` numeric or date conflict (major and unverified in deterministic mode; after judge confirmation, money / date conflicts are critical and the rest are major) | Pairs of statements from the same template with different values (amounts, days, ratios, dates, etc.) clustered into candidate pairs and handed to the judge for `conflict` / `consistent` / `unclear` | `review` |

**Confirmed vs. unverified (judge):** issues hit directly by deterministic rules are `confirmed`. Conflict candidate pairs are always listed in deterministic mode as `unverified` — they are never silently dropped. With the judge enabled: only a `conflict` verdict promotes a candidate to a confirmed issue (paraphrase duplicates become `KB-DUP-004`); `consistent` dismisses it from the report; `unclear`, failed calls, or candidates beyond `--judge-max-pairs` stay unverified. Unverified issues are scored with a light weight (1 point each, capped at 10 points total), do not trigger exit code 1 by default, and only participate in the gate with `--fail-on-unverified`.

## 30-second quick start

```bash
cp -r examples/dirty-kb ./docs/dirty-kb   # sample KB; put your own KB under ./docs/ instead
docker compose up -d
# Open http://localhost:8000 → New check → root /data/docs → relative path dirty-kb → Start check
```

![New check](docs/images/console-new-run.png)

`docker-compose.yml` mounts the host `./docs` read-only into the container at `/data/docs` (`./docs:/data/docs:ro`) and sets `KBLINT_ALLOWED_ROOTS=/data/docs`, so the Web console can only see that directory (this works the same on Windows with Docker Desktop). Because the repository's own `docs/` already contains images and documents, the sample data lives in the subdirectory `./docs/dirty-kb`; in the console, just enter `dirty-kb` as the relative path. The port defaults to `127.0.0.1:8000:8000` (localhost only). If port 8000 is taken, change `ports` in `docker-compose.yml` to something like `"127.0.0.1:8080:8000"`, then open `http://localhost:8080`. To point it at your own knowledge base, put your documents under `./docs/` (or change the mount), and update `KBLINT_ALLOWED_ROOTS` accordingly (separate multiple directories with your OS path separator: `;` on Windows, `:` on Linux / macOS).

It runs fine without a judge (deterministic mode); to enable the local or containerized Ollama judge, see the three options under [Judge](#judge-optional-local-ollama).

## Install

### Option 1: Docker Compose (recommended)

```bash
cp -r examples/dirty-kb ./docs/dirty-kb
docker compose up -d
# Open http://localhost:8000 → New check → root /data/docs → relative path dirty-kb
```

The image is `ghcr.io/duron204/kb-lint:latest` (also published as `:0.1.1` and `:0.1`, Linux amd64); `docker-compose.yml` keeps `build: .`, so it builds locally if the image is not available. The port is bound to `127.0.0.1:8000:8000` only (if 8000 is busy, change it to e.g. `"127.0.0.1:8080:8000"`). Runtime data is stored in the `kblint-data:/home/kblint/.kblint` volume (with `KBLINT_HOME=/home/kblint/.kblint` inside the container), and the container runs as the non-root user `kblint`. If you bypass Compose with a raw `docker run` on Windows Git Bash (MSYS), add `MSYS_NO_PATHCONV=1` so that `-e KBLINT_ALLOWED_ROOTS=/data/docs` is not rewritten into a host path.

### Option 2: Release wheel or pipx

Before PyPI publication, install the wheel directly from the GitHub Release:

```bash
python -m pip install "https://github.com/Duron204/kb-lint/releases/download/v0.1.1/kblint-0.1.1-py3-none-any.whl"
kblint serve
# Open http://127.0.0.1:8000
```

Once published on PyPI, `pipx install kblint` will also work. The frontend build artifacts are shipped inside the Python package, so Node is not required. The judge connects directly to your local Ollama (default `http://localhost:11434`, overridable with `OLLAMA_BASE_URL`).

### Option 3: From source (development)

Requires Python 3.11+ (see `pyproject.toml`).

```bash
uv venv && source .venv/bin/activate   # Windows PowerShell: uv venv; .venv\Scripts\activate
uv pip install -e ".[dev]"
cd web && npm ci && npm run build && cd ..
kblint serve --port 8000
pytest                 # backend and eval tests
cd web && npm run test # frontend unit tests
```

## CLI

```bash
# Local directory (deterministic mode, no Ollama needed)
kblint check --source examples/dirty-kb --out report.html --json report.json --fix-queue fix-queue.md

# Read an existing chunks.jsonl directly (chunking rules run on real chunks)
kblint check --source examples/dirty-kb-chunks/chunks.jsonl

# Dify knowledge base (API key via env var DIFY_API_KEY, or --api-key)
kblint check --source dify --base-url http://localhost/v1 --dataset-id <dataset_id>

# Qdrant collection
kblint check --source qdrant --url http://localhost:6333 --collection docs

# Enable the local Ollama judge and enforce CI gates
kblint check --source ./docs --judge ollama:qwen3:4b --fail-under 80 --fail-on critical --sarif kblint.sarif
```

Common options (run `kblint check --help` for the full list):

| Option | Description |
| --- | --- |
| `--source` | Local directory / `chunks.jsonl` path, or the keyword `dify` / `qdrant` (defaults to the config file or the current directory) |
| `--base-url`, `--dataset-id`, `--api-key` | Dify source: service URL (default `http://localhost/v1`), dataset ID, API key |
| `--url`, `--collection` | Qdrant source: service URL and collection name |
| `--judge` | `ollama:<model>` or `none`; if omitted and the config has no `judge` section, deterministic mode is used |
| `--no-judge` | Force-disable the judge and run deterministic rules only |
| `--judge-base-url` | Ollama service URL (default `OLLAMA_BASE_URL` or `http://localhost:11434`) |
| `--out`, `--json`, `--fix-queue` | Output paths for the HTML report, JSON report and fix queue (defaults: `kblint-report.html`, `report.json`, `fix-queue.md`) |
| `--sarif` | Optional: output path for the SARIF 2.1.0 report |
| `--fail-under` | Exit 1 if the health score is below this value (disabled by default) |
| `--fail-on` | `critical` / `major` / `minor` / `never`: exit 1 if any confirmed issue is at or above this severity (default `critical`) |
| `--fail-on-unverified` / `--no-fail-on-unverified` | Whether unverified issues count as a gate failure (default off) |
| `--max-candidates` | Maximum number of candidate pairs to list (default from config; `kblint.example.yaml` uses 200); applies in all modes, and pairs beyond the limit are only counted |
| `--judge-max-pairs` | Maximum number of candidate pairs sent to the judge (default 100); the rest stay unverified |
| `--config` | Config file path (default `kblint.yaml` in the current directory) |

**Exit codes:**

| Exit code | Meaning |
| ---: | --- |
| 0 | Pass: gate not triggered (`kblint init` success also returns 0) |
| 1 | Gate failed: a confirmed issue at or above `--fail-on` severity exists, the health score is below `--fail-under`, or `--fail-on-unverified` is set and unverified issues exist; `kblint init` also returns 1 if the target file already exists |
| 2 | Config / connector / judge error: invalid config or source, judge unavailable (Ollama not running or model not pulled), all judge calls failed, or report write failure |

Other commands:

```bash
kblint init                 # generate a commented kblint.yaml in the current directory (does not overwrite)
kblint version              # print the version
kblint serve --host 127.0.0.1 --port 8000   # start the local Web console
```

### Configuration

`kblint init` generates an example config; alternatively, copy [`kblint.example.yaml`](kblint.example.yaml) to `kblint.yaml`. Without `--config`, `kblint.yaml` in the current directory is read if present, otherwise defaults are used. Unknown fields in the config cause a configuration error (exit code 2). Thresholds and source arguments passed explicitly on the command line take precedence over the config file.

| Config section | Fields and defaults | Notes |
| --- | --- | --- |
| `source` | `type: files`, `path: .`; optional `base_url`, `dataset_id`, `api_key_env: DIFY_API_KEY`, `url`, `collection`, `text_field: page_content`, `field_map: {}`, `required_metadata: []` | Knowledge base source: `files` (local directory or `chunks.jsonl`), `dify` dataset, or `qdrant` collection; `field_map` maps Qdrant payload field aliases, and `required_metadata` adds required metadata fields on top of the default set |
| `judge` | Off by default (commented out in the example); when enabled: `provider: ollama` (the only supported provider), `model: qwen3:4b`, `base_url: http://localhost:11434`, `max_pairs: 100` | Local Ollama judge; omit the section for deterministic mode |
| `thresholds` | `fail_under: null`, `fail_on: critical`, `fail_on_unverified: false` | Offline gate thresholds (same meaning as the CLI options) |
| `rules` | `chunk_max_chars: 500`, `chunk_overlap: 50`, `stale_max_age_days: 365`, `near_duplicate_threshold: 0.8`, `paraphrase_min_similarity: 0.55` | Rule thresholds; parameters not listed in the example also have defaults: `min_duplicate_chars: 20`, `tiny_chunk_chars: 30`, `huge_chunk_chars: 1500`, `garbage_ratio_minor: 0.02`, `garbage_ratio_major: 0.10`, `boilerplate_min_docs: 3`, `boilerplate_doc_ratio: 0.4` |
| `max_candidates` | `200` | Maximum number of candidate pairs listed per check (applies in all modes) |
| `disable` | `[]` | Rule IDs to turn off, e.g. `["KB-NOI-003"]` |
| `severity` | `{}` | Override severity by rule ID, e.g. `{KB-DUP-001: minor}` |

When the `files` source scans a directory recursively, it automatically skips hidden directories (such as `.git`, `.venv`) and dependency directories such as `node_modules`, `venv` and `__pycache__`. `source.path: .` means the remaining `.md` / `.txt` documents under the current directory (a top-level `chunks.jsonl` takes precedence and is read as JSONL). Running `kblint init && kblint check` inside the knowledge base directory is recommended, or set `path` to an explicit path (e.g. `./docs`) in the config.

## Web console

Run `kblint serve` (default `127.0.0.1:8000`) or `docker compose up -d`, then open `http://localhost:8000`. The console is a FastAPI + Vue 3 SPA with three pages: New, Run & report (sharing `/runs/:id`), and History:

- `/` **New check**: choose one of three data sources (local directory / Dify knowledge base / Qdrant collection) with a "Test connection" button; pick a root directory from the `KBLINT_ALLOWED_ROOTS` whitelist and enter a relative path; choose a judge from the dropdown (no judge / local Ollama models detected); set thresholds (`fail-under`, `fail-on`, whether unverified issues count as failures); an "Advanced options" collapsible section covers `field_map` and `required_metadata`.
- `/runs/:id` **Running and report share one route**: while running, the page polls status and step progress (fetch → rule checks → judge review x/y → generate report); when done, it shows the health score, category scores, issue statistics (critical / major / minor / unverified), an issue list filterable by category / severity / status, side-by-side source snippets, and the fix queue. Exports to HTML / JSON / Markdown are available via `GET /api/runs/{id}/export?format=html|json|md`.
- `/history` **History**: all check runs (time, source, judge, health score, status); filter by source to see a health-score trend line chart, and view or delete individual runs.

![History and score trend](docs/images/console-history.png)

Storage and environment variables:

- `KBLINT_HOME`: root directory for **Web console** (`kblint serve` / Docker) runtime data, default `~/.kblint`. Each check writes to `$KBLINT_HOME/runs/<run_id>/` (`report.json`, `report.html`, `fix-queue.md`), with the index in `$KBLINT_HOME/kblint.db`. Inside the Docker image it defaults to `/home/kblint/.kblint` (the Compose file mounts the `kblint-data` volume). The CLI `kblint check` does not use `KBLINT_HOME`: HTML / JSON / fix queue go to `--out` / `--json` / `--fix-queue` (defaults in the current directory), and the judge cache goes to `.kblint/cache.json` in the current directory.
- `KBLINT_ALLOWED_ROOTS`: whitelist of local directories the Web console may access, separated by your OS path separator. If unset, only the server process's current working directory is allowed. The backend validates resolved real paths by prefix, rejecting `..` traversal and symlink escapes. Docker sets it to `/data/docs`. Local CLI runs are not restricted by it.
- Other API endpoints: `/api/health`, `/api/runs`, `/api/runs/{id}`, `/api/runs/{id}/export`, `/api/fs/roots`, `/api/fs/list`, `/api/judge/status`, `/api/sources/test`.

> **Security note:** `kblint serve` listens on `127.0.0.1` only by default, and Docker Compose also binds only `127.0.0.1:8000:8000` (localhost only). **v0.1 has no login or authentication** — do not expose it to the public internet. For a LAN demo, explicitly change the binding to `8000:8000` or use `--host 0.0.0.0` (the latter prints a warning at startup) at your own risk.

## Judge (optional, local Ollama)

The judge is an optional second layer of checks: deterministic rules first shortlist candidate pairs, and a small local model reviews only those candidates — no full scan, and no cloud API required.

```bash
ollama pull qwen3:4b
kblint check --source ./docs --judge ollama:qwen3:4b
```

- Default model is `qwen3:4b`; with 8 GB of VRAM you can try `qwen3:8b` (`--judge ollama:qwen3:8b`, or change `judge.model` in the config file). Use a chat model (such as `qwen3:4b` or `qwen2.5-coder:7b`); embedding models like `bge-m3` cannot serve as a judge, and the Web console's judge dropdown filters them out automatically.
- Service URL precedence: `--judge-base-url` > config `judge.base_url` > env var `OLLAMA_BASE_URL` > `http://localhost:11434`.
- The judge handles three kinds of candidates: conflict / consistent (`KB-CON-001`), paraphrase duplicates (`KB-DUP-004`, extracted only when the judge is enabled), and review suggestions for multi-version coexistence (`KB-STA-002`). It calls `POST /api/chat` with `format=json` and `temperature=0`, and asks the model to return `{"verdict": "conflict|consistent|unclear", "reason": ..., "suggestion": ...}`.
- Results are cached by (model name + prompt version + candidate kind + hash of both chunk texts) in `.kblint/cache.json` in the CLI's current directory (or `$KBLINT_HOME/cache.json` for the Web console), so repeated runs are instant. The cache key is a sha256 hash and the value is the judge's `verdict` / `reason` / `suggestion`; `reason` may quote source text (the source itself is not stored). Do not upload the cache publicly either — redact it before sharing.
- Failure semantics: if the preflight `check_ready()` finds Ollama unreachable or the model not pulled, KB Lint exits with code 2 and suggests `ollama pull <model>`. If a single call fails during the scan and still fails after one retry, that candidate is marked `unverified` (counted in `judge_meta.pairs_failed`) and the run continues. If every call fails (0 successes), the report is still written but the exit code is 2. An `unclear` verdict keeps the candidate unverified and attaches the judge's reason.
- Unverified issues do not fail the gate by default; only `--fail-on-unverified` triggers exit code 1.
- Scoring difference between `--no-judge` and judge-enabled runs: the report includes `score`, `confirmed_penalty` and `unverified_penalty`. Confirmed issues deduct by severity (critical 12 / major 4 / minor 1, normalized by chunk-count density and capped at 40 per category); unverified issues deduct 1 point each, capped at 10 total. For the same knowledge base, enabling the judge turns confirmed conflicts from a light unverified deduction into a heavy confirmed deduction (money / date conflicts are critical), so the health score is usually lower but closer to the real risk.
- `--max-candidates` and `--judge-max-pairs` are two independent limits: the former caps the candidate pairs listed in all modes (truncated pairs are only counted, written to `stats.candidate_pairs_truncated`, and produce no issues or deductions); the latter limits only how many candidates are sent to the judge — the rest are still listed as unverified and counted in `judge_meta.pairs_unreviewed`.

### Connecting Ollama to the Docker setup

1. **Reuse host Ollama (recommended on Windows / macOS to use the GPU directly):** `docker-compose.yml` already sets `OLLAMA_BASE_URL=${OLLAMA_BASE_URL:-http://host.docker.internal:11434}` (overridable with the same-named environment variable). Docker Desktop (Windows / macOS) can usually reach host Ollama via `host.docker.internal` with **no change to `OLLAMA_HOST`**; if the console's judge status shows it cannot reach Ollama (common with Linux Docker Engine), set `OLLAMA_HOST=0.0.0.0`, restart Ollama and retry. Then pull the model on the host:

   ```bash
   ollama pull qwen3:4b
   ```

   Setting `OLLAMA_HOST=0.0.0.0` on Linux makes the local Ollama listen on all interfaces — only do this on trusted networks. On Windows, to set it persistently, add a system environment variable and restart Ollama Desktop (PowerShell's `$env:OLLAMA_HOST="0.0.0.0"` only affects the current session and is not inherited by Ollama Desktop launched from the Start menu).
2. **Ollama in a container:** start the `ollama` service with `--profile ollama` and point `OLLAMA_BASE_URL` at the container network:

   ```bash
   OLLAMA_BASE_URL=http://ollama:11434 docker compose --profile ollama up -d
   docker compose exec ollama ollama pull qwen3:4b
   ```

   GPU reservation on Linux + NVIDIA and Docker GPU on Windows (WSL2 + NVIDIA Container Toolkit) are optional advanced setups.
3. **No judge (deterministic mode):** just run `docker compose up -d`; all 7 categories of deterministic rules work, and conflict candidates are listed in the report as unverified.

## GitHub Action

Copy [`examples/workflows/kblint.yml`](examples/workflows/kblint.yml) into your repository's `.github/workflows/` to use the Action directly (inside this repository, `uses: ./` also works). The core is a single step:

```yaml
- name: Run kblint check
  uses: Duron204/kb-lint@v0.1.1
  with:
    source: files
    path: ./docs
    fail-under: "80"
    fail-on: critical
    sarif: kblint.sarif

- name: Upload SARIF to GitHub Code Scanning
  if: always()
  uses: github/codeql-action/upload-sarif@v3
  with:
    sarif_file: kblint.sarif
```

`action.yml` is a composite Action (with the `branding` metadata required by the GitHub Marketplace). Its inputs:

| Input | Default | Description |
| --- | --- | --- |
| `source` | `files` | Knowledge base source: `files` (local directory / JSONL), `dify`, or `qdrant` |
| `path` | `.` | Local directory or `chunks.jsonl` path (used when `source=files`) |
| `base-url` | empty | Dify service URL (optional; CLI default `http://localhost/v1`) |
| `dataset-id` | empty | Dify dataset ID (required when `source=dify`) |
| `url` | empty | Qdrant service URL (required when `source=qdrant`) |
| `collection` | empty | Qdrant collection name (required when `source=qdrant`) |
| `fail-under` | empty | Minimum health score; leave empty to disable the score threshold |
| `fail-on` | `critical` | Fail at this severity: `critical` / `major` / `minor` / `never` |
| `fail-on-unverified` | `false` | When `true`, unverified issues fail the check |
| `config` | empty | Path to a `kblint.yaml` config file (optional) |
| `judge` | empty | Judge configuration, e.g. `ollama:qwen3:4b`; empty means deterministic mode |
| `judge-base-url` | empty | Ollama service URL (optional) |
| `sarif` | empty | SARIF output path (optional; left in the workspace for a caller's `upload-sarif` step) |

Dify authentication uses the `DIFY_API_KEY` environment variable (recommended as a workflow secret), not an Action input. The Action installs `kblint` from the GitHub Release (no PyPI dependency), runs `kblint check`, writes the health score / confirmed / unverified / severity and category statistics into the step summary, and uploads `kblint-report.html`, `report.json`, `fix-queue.md` and the optional SARIF as an artifact.

> Note: the non-empty defaults for `path` (`.`) and `fail-on` (`critical`) are passed explicitly to the CLI and therefore override `source.path` / `thresholds.fail_on` from a `config` file. When using `config`, explicitly set matching values in `with`.

GitHub-hosted runners have no GPU, so **CI runs deterministic mode by default**: all 7 categories of deterministic rules gate as usual, and conflict candidates appear in the step summary as unverified. To use the judge, run it locally or on a self-hosted runner (`judge: ollama:qwen3:4b` + `judge-base-url`). SARIF output integrates with GitHub Code Scanning.

## Benchmark summary

> **Self-built synthetic goldset — not a third-party benchmark.** All figures below are measured on this project's own synthetic datasets (`eval/goldset`, `eval/pairs`). The methodology, metric definitions and limitations are documented in [eval/README.md](eval/README.md).

### Deterministic rules (precision / recall)

| Run | Issues | Defects | Precision | Recall |
| --- | ---: | ---: | ---: | ---: |
| dirty / documents | 92 | 92 | 1.000 | 1.000 |
| dirty / chunks.jsonl | 12 | 12 | 1.000 | 1.000 |
| dirty / Dify-like splitter | 3 | 3 | 1.000 | 1.000 |
| mixed / documents | 10 | 11 | 1.000 | 1.000 |
| clean / documents | 0 | 0 | 1.000 | 1.000 |

`dirty / documents` by category:

| Category | Issues | Defects | Precision | Recall |
| --- | ---: | ---: | ---: | ---: |
| duplicate | 14 | 14 | 1.000 | 1.000 |
| stale | 12 | 12 | 1.000 | 1.000 |
| noise | 36 | 36 | 1.000 | 1.000 |
| metadata | 10 | 10 | 1.000 | 1.000 |
| sensitive | 10 | 10 | 1.000 | 1.000 |
| conflict | 10 | 10 | 1.000 | 1.000 |

### Judge (local Ollama)

Judge accuracy **has not been measured yet** on the author's machine: the evaluation has not been run against the labeled candidate pairs with a local Ollama model, so no judge accuracy numbers are shown. To reproduce:

```bash
python eval/run_judge_eval.py --models qwen3:4b
```

### Scale evaluation (200 documents / 1000 chunks, base date 2026-12-22)

| Mode | Time (s) | Health score | Confirmed | Unverified | Judge calls | Peak VRAM (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No judge | 1.7 | 94 | 9 | 5 | — | — |

The judge-enabled scale run has also not been completed on the author's machine yet (it requires local Ollama with the model pulled). To reproduce:

```bash
python eval/run_scale_eval.py --judge-model qwen3:4b
```

### Method and limitations

- Base date **2026-12-22**; three self-built synthetic knowledge bases in `eval/goldset` (`clean` / `dirty` / `mixed`) plus 120 author-labeled candidate pairs in `eval/pairs/labeled.jsonl` (60 `conflict` + 60 `paraphrase`).
- Deterministic rules: `python eval/run_rules_eval.py` compares findings against injected defects in `defects.json` to compute precision / recall, writing `eval/results/rules.json`. When a denominator is 0, the metric is recorded as 1.0 (no issues means no false positives; no defects means no misses).
- Judge: `python eval/run_judge_eval.py --models qwen3:4b` (the script defaults to `qwen3:4b,qwen3:8b`) computes accuracy / precision / recall on the 120 labeled pairs, writing `eval/results/judge.json`.
- Scale: `python eval/run_scale_eval.py` measures no-judge time on 200 documents / 1000 chunks; `python eval/run_scale_eval.py --judge-model qwen3:4b` adds judge time, judge call counts and peak VRAM sampled via `nvidia-smi`, writing `eval/results/scale.json`.
- **Limitations:** the data is template-generated Chinese synthetic data, and labels come from a single author; rule thresholds were tuned on the synthetic set; there are no real Dify / Qdrant exports or real PDF / Word corruption; real-world precision / recall may be noticeably lower than 1.000. Scale timing is a single-machine measurement, and the judge evaluation only covers local Ollama `qwen3:4b` / `qwen3:8b` on templated short sentences. See [eval/README.md](eval/README.md) for full details.

## Comparison with similar tools

| Tool | Focus | Language | Judge | Connectors | Chunking breakage | Fix queue | Web / Docker | CI gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **KB Lint** | RAG knowledge-base content quality audit + CI gate | Chinese documents / Chinese reports | Local Ollama (`qwen3:4b` / `qwen3:8b`) reviews conflicts, paraphrase duplicates and multiple versions | Local directory / `chunks.jsonl`, Dify, Qdrant | Yes (`KB-CHK-001`–`004`) | Yes (`re-ingest` / `re-chunk` / `delete` / `review`) | Web console + one-command Docker Compose | GitHub Action + SARIF + exit-code gate |
| [sumankrsh/rag-index-audit](https://github.com/sumankrsh/rag-index-audit) | Knowledge base index audit + scoring + CI gate | English | None (offline deterministic; explicitly no semantic contradictions) | Folder / JSONL | No | No | No | Yes (`--fail-on` / `--min-score` + SARIF) |
| [karthikcsq/doclint](https://github.com/karthikcsq/doclint) | Conflict / incompleteness / drift checks (Alpha) | English | Optional LLM verification | No Dify / Qdrant | No | No | No | CLI-first |
| [ragas](https://github.com/explodinggradients/ragas) | RAG answer-quality evaluation (faithfulness, etc.) | Mostly English | LLM-as-judge (often cloud) | No knowledge-base connectors | Not checked | No | Web dashboard | Evaluates answers, not the knowledge base itself |
| [deepeval](https://github.com/confident-ai/deepeval) | LLM application evaluation framework (unit-test style) | Mostly English | LLM-as-judge / metrics | No knowledge-base connectors | Not checked | No | Web / experiment tracking | pytest-style evaluation of answers, not the knowledge base |

Star counts were verified on 2026-12-22 via the GitHub API (`explodinggradients/ragas` now redirects to `vibrantlabsai/ragas`): rag-index-audit **0★**, doclint **1★**, ragas **16,665★**, deepeval **20,399★**.

How KB Lint differs: a local Qwen judge (semantic contradictions and stale-content review), direct Dify / Qdrant connectors, Chinese-document and chunking-breakage rules, a fix queue, a Web console and one-command Docker. It has already adopted sensitive-information checks from rag-index-audit (Chinese: mobile / national ID / bank card / email), lifecycle fields, rule IDs with `disable` / `severity` overrides, and SARIF; retrieval logs are planned for v0.2. From doclint, semantic candidate recall (Ollama embeddings), broken links / empty-promise sections, and content-hash incremental caching are planned for v0.2. Answer evaluation, hallucination detection and knowledge graphs from ragas / deepeval are non-goals.

## Privacy & security

- **Reports, exports and the fix queue contain raw knowledge-base snippets** (including the context around sensitive values) — **do not upload them publicly** to issues, screenshots or sample repositories; redact or mask them before sharing. The judge cache (CLI: `.kblint/cache.json` in the current directory; Web: `$KBLINT_HOME/cache.json`) stores sha256-hash keys and the judge's `verdict` / `reason` / `suggestion` values, where `reason` may quote source text; do not upload it publicly either, and check for redaction before sharing.
- Sensitive-information rules only report high-confidence matches (national ID check digit / bank card Luhn), and sensitive values are redacted in reports and exports (e.g. `138****1234`); however, the surrounding snippet is still the original text and may allow the information to be inferred.
- Data stays local throughout: no cloud API calls; the judge only talks to the local Ollama you specify; no vectors are stored and no knowledge base is uploaded.
- API keys such as `DIFY_API_KEY` are used only in request memory / environment variables; they are never written to a database, logged, or included in reports.
- The Web console (`kblint serve`) listens on `127.0.0.1` only by default, and Docker Compose also binds only `127.0.0.1:8000:8000`. **v0.1 has no login or authentication — do not expose it to the public internet.** Using `--host 0.0.0.0` or changing Compose to `8000:8000` is only for LAN demos at your own risk (the former prints a warning). Local directory access is restricted by the `KBLINT_ALLOWED_ROOTS` whitelist and a resolved-real-path prefix check that rejects `..` traversal and symlink escapes.
- Web console runtime data (report files and the SQLite index) is stored under `KBLINT_HOME` (default `~/.kblint`); the CLI `kblint check` writes reports to the current directory by default (`--out` / `--json` / `--fix-queue`) and the judge cache to `.kblint/cache.json`. On shared machines, mind the read permissions of these directories.

## Validation & feedback

- Validation status and beta feedback (synthetic benchmark done; real-user interviews, beta feedback and the local Ollama judge evaluation are still being collected): [docs/launch/validation.md](docs/launch/validation.md)
- v0.1.1 release notes: [docs/launch/release-notes-v0.1.1.md](docs/launch/release-notes-v0.1.1.md)

Beta feedback is welcome. Use the GitHub Issue templates at [issues/new/choose](https://github.com/Duron204/kb-lint/issues/new/choose):

- **False positive / miss report** (`.github/ISSUE_TEMPLATE/false_positive.yml`, label `false-positive`): select the rule ID (all 25 rule IDs are listed, plus "not sure / other"), the kind (false positive / miss), and the source (local files / Dify / Qdrant), then attach a **redacted** minimal snippet with the actual vs. expected behavior.
- **Bug report** and **feature request** templates are also available.

## License

MIT — see [LICENSE](LICENSE).

---

[简体中文](README.md) | English
