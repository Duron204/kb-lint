# KB Lint

[English](README.en.md)

[![CI](https://github.com/Duron204/kb-lint/actions/workflows/ci.yml/badge.svg)](https://github.com/Duron204/kb-lint/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Duron204/kb-lint?display_name=tag&color=green)](https://github.com/Duron204/kb-lint/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](pyproject.toml)
[![Docker](https://img.shields.io/badge/GHCR-ghcr.io%2Fduron204%2Fkb--lint-blue?logo=docker&logoColor=white)](https://github.com/Duron204/kb-lint/pkgs/container/kb-lint)

同一家公司的知识库里，躺着两份《差旅报销制度》：2024 版写着「住宿报销上限 800 元/晚」，报销申请须在出差结束后 15 个工作日内提交；2025 版把上限提到 1500 元/晚，时限放宽到 30 日内，并自 2025 年 2 月 1 日起施行。

对员工来说，这是新旧制度并存；对 RAG 知识库来说，这是两个都会被检索到的文档块。有人问 AI 客服「出差住宿一晚最多能报多少」，这次检索到 2024 版就答 800 元，下次检索到 2025 版就答 1500 元——检索没坏，模型也没坏，是知识库本身脏了。如果没人先扫一遍库，这种矛盾会一直藏在分块和检索索引里，直到用户发现同一个问题有两个答案。

KB Lint 是给这种知识库做「体检」的本地工具：它不改你的文档，只把重复、过期、互相矛盾、被切碎的内容找出来，给出 0–100 健康分、中文体检报告和可执行的修复队列，也能接进 CI 当门禁。基础检查全部是确定性规则，不需要大模型，也不调用云端 API。

![体检报告控制台](docs/images/console-run-detail.png)

## 它能发现什么

仓库自带的 `examples/dirty-kb` 就是一个 6 篇文档的迷你脏知识库：上面那对差旅制度、重复的 FAQ 问答块、被切断的明细表、OCR 残留的乱码、缺失的 `title`，以及一份含测试用身份证号 / 银行卡号 / 手机号 / 邮箱的填写示例都在里面。KB Lint 能发现：

- **重复文档与重复块**：整篇重复或近重复的文档、完全相同的块，以及换种说法的同义重复（判官确认）。
- **过期知识**：超龄文档、同族多版本并存、已过期或被取代仍并存、草稿 / 撤回 / 归档、复核逾期、尚未生效。
- **数字 / 日期冲突候选**：同模板但数值不同的陈述句对，例如「800 元/晚 ↔ 1500 元/晚」「15 个工作日 ↔ 30 日」；确定性模式下列为「待复核」，启用本地 Ollama 判官确认后才升级为已确认问题（金额 / 日期类为 critical）。
- **被切断的表格与标题**：Markdown 表格从中间被切开、块以标题结尾没有正文、过短或过长的块、句子中途截断。
- **编码噪声**：乱码字符、UTF-8 被误解码产生的 mojibake、跨文档重复的页眉页脚、全半角标点混杂。
- **缺失元数据**：缺 `document_id` / `title` / `source` 等字段，或配置要求必填的 `date` 等。
- **敏感信息**：身份证号、银行卡号、手机号、邮箱；报告与导出里的敏感值已脱敏（如 `138****1234`）。
- **中文体检报告与修复队列**：0–100 健康分、按类别 / 严重度 / 状态筛选的问题列表、原文片段对照，以及 `delete` / `re-ingest` / `re-chunk` / `review` 修复建议。

基础检查（7 类确定性规则）开箱即用，不必先装模型；想让判官复核矛盾、同义重复和多版本并存，再接本机 Ollama（默认 `qwen3:4b`，显存允许可用 `qwen3:8b`），数据全程留在本机。输入支持本地目录 / `chunks.jsonl`、Dify 知识库和 Qdrant 集合；可以用命令行跑，也可以用 Web 控制台、Docker Compose 或 GitHub Action。

## 30 秒体验

```bash
cp -r examples/dirty-kb ./docs/dirty-kb   # 示例知识库；换成自己的库就放到 ./docs/ 下
docker compose up -d
# 打开 http://localhost:8000 → 新建体检 → 根目录选 /data/docs → 相对路径填 dirty-kb → 开始体检
```

![新建体检](docs/images/console-new-run.png)

`docker-compose.yml` 把宿主机 `./docs` 只读挂载到容器内的 `/data/docs`（`./docs:/data/docs:ro`），并设置 `KBLINT_ALLOWED_ROOTS=/data/docs`，所以 Web 控制台里只能看到这个目录（Windows + Docker Desktop 同样适用）。仓库自带的 `docs/` 里已有图片和文档，所以示例数据放在子目录 `./docs/dirty-kb`，在控制台里相对路径填 `dirty-kb` 即可。端口默认绑定 `127.0.0.1:8000:8000`（仅本机可访问）；若 8000 已被占用，把 `docker-compose.yml` 的 `ports` 改成如 `"127.0.0.1:8080:8000"` 后重试，并打开对应的 `http://localhost:8080`。想换成自己的知识库目录：把文档放进 `./docs/`（或改挂载路径），并同步修改 `KBLINT_ALLOWED_ROOTS`（多个目录用系统路径分隔符分开，Windows 用 `;`，Linux / macOS 用 `:`）。

默认不接判官也能跑（确定性模式）；要启用本机或容器里的 Ollama 判官，见[安装](#安装)里的三种接法。

## 它检查什么

7 类检查，共 25 条规则编号（23 条确定性规则 + 判官确认时产出的 `KB-DUP-004` 与待判定的 `KB-CON-001`；每条规则有稳定 ID，可用 `disable` / `severity` 按 ID 关闭或覆盖严重度）：

| 类别 | 规则编号与默认严重度 | 能发现什么 | 修复动作 |
| --- | --- | --- | --- |
| 重复 `duplicate` | `KB-DUP-001` 精确重复块（major）、`KB-DUP-002` 近重复块（major）、`KB-DUP-003` 重复 / 近重复文档（major）、`KB-DUP-004` 同义重复（判官确认，major） | 归一化文本完全相同的块、2-gram Jaccard 达阈值的近重复块对、整篇重复或近重复文档；启用判官时还会把“同一信息换种说法”的同义重复标为 `KB-DUP-004` | `delete`（未确认的同义重复为 `review`） |
| 过期 `stale` | `KB-STA-001` 文档超龄（major，默认 365 天）、`KB-STA-002` 多版本并存（major）、`KB-STA-003` 已过期（major）、`KB-STA-004` 被取代仍并存（major）、`KB-STA-005` 草稿 / 撤回 / 归档（major）、`KB-STA-006` 复核逾期（minor）、`KB-STA-007` 尚未生效（major） | `date` 早于时效上限、同族多版本同时存在（保留最新、标记旧版）、`expires` / `valid_until` 已过期、`superseded_by` 非空、`status` 为 draft / withdrawn / archived、`review_by` 早于今天、`effective` 晚于今天 | `delete` / `re-ingest` / `review` |
| 切块断裂 `chunking` | `KB-CHK-001` 断表（major）、`KB-CHK-002` 孤立标题（minor）、`KB-CHK-003` 文本块过短 <30 字（minor）/ 过长 >1500 字（major）、`KB-CHK-004` 截断（以逗号、顿号、分号、冒号结尾，major） | Markdown pipe 表格被从中间切断、块以标题结尾且没有正文、超短 / 超长块、句中截断；对 `chunks.jsonl` 的真实块和内置“类 Dify”切块器输出都生效 | `re-chunk` |
| 编码噪声 `noise` | `KB-NOI-001` 乱码字符（minor，占比高升 major）、`KB-NOI-002` mojibake 乱码串（major）、`KB-NOI-003` 跨文档重复页眉页脚 / 样板行（minor）、`KB-NOI-004` 全半角标点混杂（minor） | U+FFFD、私用区、控制字符；UTF-8 被按 Latin-1 / CP1252 误解码的典型片段；达到阈值的重复样板行；同一块内全角与半角标点混用 | `re-ingest` |
| 缺失元数据 `metadata` | `KB-MET-001` 缺失元数据字段（minor） | 缺 `document_id` / `title` / `source` 等字段（只检查该连接器“能提供”的字段；配置了 `required_metadata` 的字段如 `date` 也查） | `re-ingest` |
| 敏感信息 `sensitive` | `KB-SEN-001` 身份证号（critical）、`KB-SEN-002` 银行卡号（critical）、`KB-SEN-003` 手机号（major）、`KB-SEN-004` 邮箱（major） | 校验位合法的 18 位身份证（GB 11643）、Luhn 通过的 16–19 位银行卡、大陆手机号、邮箱；**报告与导出中敏感值已脱敏**（如 `138****1234`） | `review` |
| 矛盾候选 `conflict` | `KB-CON-001` 数字或日期矛盾（确定性模式为待复核 major；判官确认后金额 / 日期类为 critical，其余 major） | 同模板、数值不同的陈述句对（金额、天数、比例、日期等）聚成候选对，交给判官判定 `conflict` / `consistent` / `unclear` | `review` |

**已确认 / 待复核（判官）**：确定性规则直接命中的问题为 `confirmed`（已确认）；矛盾候选对在确定性模式下全部以 `unverified`（待复核）列出，不会被静默忽略。启用判官后：判官答 `conflict` 才升级为已确认问题（同义重复升级为 `KB-DUP-004`），答 `consistent` 则驳回不进报告，答 `unclear`、调用失败或超出 `--judge-max-pairs` 的候选保持待复核。待复核问题轻权重计分（每项 1 分、总封顶 10 分），默认不触发退出码 1，加 `--fail-on-unverified` 才参与门禁。

## 安装

### 方式一：Docker Compose 一键（首选）

```bash
cp -r examples/dirty-kb ./docs/dirty-kb
docker compose up -d
# 打开 http://localhost:8000 → 新建体检 → 根目录选 /data/docs → 相对路径填 dirty-kb
```

镜像为 `ghcr.io/duron204/kb-lint:latest`（`docker-compose.yml` 同时保留 `build: .`，本地没有镜像时会构建），端口只绑定本机 `127.0.0.1:8000:8000`（若 8000 已被占用，改成如 `"127.0.0.1:8080:8000"`），数据卷 `kblint-data:/home/kblint/.kblint`（容器内 `KBLINT_HOME=/home/kblint/.kblint`），以非 root 用户 `kblint` 运行。如果绕过 compose 直接 `docker run`，在 Windows Git Bash（MSYS）下请加 `MSYS_NO_PATHCONV=1`，避免 `-e KBLINT_ALLOWED_ROOTS=/data/docs` 被改写成宿主机路径。

判官（Ollama）三种接法：

1. **复用本机 Ollama（Windows / macOS 推荐，直接用 GPU）**：`docker-compose.yml` 已配好 `OLLAMA_BASE_URL=${OLLAMA_BASE_URL:-http://host.docker.internal:11434}`（可用同名环境变量覆盖）。Docker Desktop（Windows / macOS）通常可直接通过 `host.docker.internal` 访问本机 Ollama，**无需修改 `OLLAMA_HOST`**；如果控制台的判官状态显示连不上 Ollama（常见于 Linux Docker Engine），再设置 `OLLAMA_HOST=0.0.0.0` 重启 Ollama 后重试。然后在宿主机拉取模型：

   ```bash
   ollama pull qwen3:4b
   ```

   Linux 上设置 `OLLAMA_HOST=0.0.0.0` 会让本机 Ollama 监听所有网卡，请只在可信网络中这样配置；Windows 上如需设置，写入系统环境变量后重启 Ollama Desktop（PowerShell 里的 `$env:OLLAMA_HOST="0.0.0.0"` 仅当前会话有效，开始菜单启动的 Ollama Desktop 不会继承）。
2. **纯容器 Ollama**：用 `--profile ollama` 启动 `ollama` 服务，并把 `OLLAMA_BASE_URL` 指到容器网络：

   ```bash
   OLLAMA_BASE_URL=http://ollama:11434 docker compose --profile ollama up -d
   docker compose exec ollama ollama pull qwen3:4b
   ```

   Linux + NVIDIA 的 GPU 预留、Windows 的 Docker GPU（WSL2 + NVIDIA Container Toolkit）属于可选进阶配置。
3. **不接判官（确定性模式）**：直接 `docker compose up -d` 即可，7 类确定性规则照常工作，矛盾候选以“待复核”列在报告里。

### 方式二：安装 release wheel 或使用 pipx

PyPI 发布前，直接从 GitHub Release 安装 wheel：

```bash
python -m pip install "https://github.com/Duron204/kb-lint/releases/download/v0.1.1/kblint-0.1.1-py3-none-any.whl"
kblint serve
# 打开 http://127.0.0.1:8000
```

PyPI 发布后也可以 `pipx install kblint`。前端构建产物随 Python 包分发，不需要装 Node；判官直接连本机 Ollama（默认 `http://localhost:11434`，可用 `OLLAMA_BASE_URL` 覆盖）。

### 方式三：源码开发

```bash
uv venv && source .venv/bin/activate   # Windows PowerShell：uv venv; .venv\Scripts\activate
uv pip install -e ".[dev]"
cd web && npm ci && npm run build && cd ..
kblint serve --port 8000
pytest                 # 后端与评测测试
cd web && npm run test # 前端单元测试
```

## 命令行

```bash
# 本地目录（确定性模式，不需要 Ollama）
kblint check --source examples/dirty-kb --out report.html --json report.json --fix-queue fix-queue.md

# 直接读现成的 chunks.jsonl（按真实分块跑切块规则）
kblint check --source examples/dirty-kb-chunks/chunks.jsonl

# Dify 知识库（API key 用环境变量 DIFY_API_KEY，或 --api-key）
kblint check --source dify --base-url http://localhost/v1 --dataset-id <dataset_id>

# Qdrant 集合
kblint check --source qdrant --url http://localhost:6333 --collection docs

# 启用本机 Ollama 判官，并做 CI 门禁
kblint check --source ./docs --judge ollama:qwen3:4b --fail-under 80 --fail-on critical --sarif kblint.sarif
```

常用选项（全部以 `kblint check --help` 为准）：

| 选项 | 说明 |
| --- | --- |
| `--source` | 本地目录 / `chunks.jsonl` 路径，或关键字 `dify` / `qdrant`（默认读配置或当前目录） |
| `--base-url`、`--dataset-id`、`--api-key` | Dify 源：服务地址（默认 `http://localhost/v1`）、数据集 ID、API key |
| `--url`、`--collection` | Qdrant 源：服务地址与集合名 |
| `--judge` | `ollama:<model>` 或 `none`；不写且配置无 `judge` 段时为确定性模式 |
| `--no-judge` | 强制禁用判官，只跑确定性规则 |
| `--judge-base-url` | Ollama 服务地址（默认 `OLLAMA_BASE_URL` 或 `http://localhost:11434`） |
| `--out`、`--json`、`--fix-queue` | HTML 报告、JSON 报告、修复队列输出路径（默认 `kblint-report.html`、`report.json`、`fix-queue.md`） |
| `--sarif` | 可选：SARIF 2.1.0 报告输出路径 |
| `--fail-under` | 健康分低于该值即退出 1（默认不启用） |
| `--fail-on` | `critical` / `major` / `minor` / `never`，存在不低于该严重度的已确认问题即退出 1（默认 `critical`） |
| `--fail-on-unverified` / `--no-fail-on-unverified` | 是否把待复核问题算作门禁失败（默认关） |
| `--max-candidates` | 最多列出多少对候选（默认取自配置，`kblint.example.yaml` 为 200），所有模式都生效；超出的只计数不列出 |
| `--judge-max-pairs` | 最多送多少对候选给判官复核（默认 100）；超出的保持待复核 |
| `--config` | 配置文件路径（默认当前目录的 `kblint.yaml`） |

**退出码**：

| 退出码 | 含义 |
| ---: | --- |
| 0 | 通过：未触发门禁（`kblint init` 成功也返回 0） |
| 1 | 门禁未过：存在不低于 `--fail-on` 严重度的已确认问题、健康分低于 `--fail-under`，或 `--fail-on-unverified` 且存在待复核问题；`kblint init` 目标文件已存在时也返回 1 |
| 2 | 配置 / 连接器 / 判官错误：配置或来源非法、判官不可用（Ollama 没起或模型未拉取）、判官调用全部失败、报告写出失败 |

其他命令：

```bash
kblint init                 # 在当前目录生成带注释的 kblint.yaml（已存在则不覆盖）
kblint version              # 打印版本号
kblint serve --host 127.0.0.1 --port 8000   # 启动本地 Web 控制台
```

## 配置

`kblint init` 会生成示例配置；也可以直接复制仓库里的 [`kblint.example.yaml`](kblint.example.yaml) 为 `kblint.yaml`。未指定 `--config` 时，当前目录存在 `kblint.yaml` 就读取，否则使用默认值；配置里出现未知字段会报配置错误（退出码 2）。命令行显式传入的阈值与来源参数优先于配置文件。

| 配置段 | 字段与默认值 | 说明 |
| --- | --- | --- |
| `source` | `type: files`、`path: .`；可选 `base_url`、`dataset_id`、`api_key_env: DIFY_API_KEY`、`url`、`collection`、`text_field: page_content`、`field_map: {}`、`required_metadata: []` | 知识库来源：`files` 本地目录或 `chunks.jsonl`、`dify` 知识库、`qdrant` 集合；`field_map`（Qdrant payload 字段别名映射）与 `required_metadata`（在默认检查集合上追加必填元数据字段） |
| `judge` | 默认关闭（示例中注释掉）；启用后 `provider: ollama`（当前仅支持 ollama）、`model: qwen3:4b`、`base_url: http://localhost:11434`、`max_pairs: 100` | 本地 Ollama 判官；不写这一段即确定性模式 |
| `thresholds` | `fail_under: null`、`fail_on: critical`、`fail_on_unverified: false` | 离线门禁阈值（与命令行同名参数含义一致） |
| `rules` | `chunk_max_chars: 500`、`chunk_overlap: 50`、`stale_max_age_days: 365`、`near_duplicate_threshold: 0.8`、`paraphrase_min_similarity: 0.55` | 规则阈值；未在示例中列出的规则参数也有默认值：`min_duplicate_chars: 20`、`tiny_chunk_chars: 30`、`huge_chunk_chars: 1500`、`garbage_ratio_minor: 0.02`、`garbage_ratio_major: 0.10`、`boilerplate_min_docs: 3`、`boilerplate_doc_ratio: 0.4` |
| `max_candidates` | `200` | 单次检查最多列出的候选对数（所有模式生效） |
| `disable` | `[]` | 要关闭的规则编号列表，例如 `["KB-NOI-003"]` |
| `severity` | `{}` | 按规则编号覆盖严重度，例如 `{KB-DUP-001: minor}` |

`files` 源递归扫描目录时会自动跳过隐藏目录（如 `.git`、`.venv`）以及 `node_modules`、`venv`、`__pycache__` 等依赖目录；`source.path: .` 表示当前目录下剩余的 `.md` / `.txt` 文档（顶层有 `chunks.jsonl` 时优先按 jsonl 读取）。建议在知识库目录内运行 `kblint init && kblint check`，或在配置里把 `path` 写成明确路径（例如 `./docs`）。

## Web 控制台

`kblint serve`（默认 `127.0.0.1:8000`）或 `docker compose up -d` 后打开 `http://localhost:8000`。控制台是 FastAPI + Vue3 SPA，三个页面：新建、运行与报告（共用 `/runs/:id`）、历史：

- `/` **新建体检**：数据源三选一（本地目录 / Dify 知识库 / Qdrant 集合），可“测试连接”；从 `KBLINT_ALLOWED_ROOTS` 白名单里选根目录、填相对路径；判官下拉（无判官 / 本机 Ollama 检测到的模型）；阈值（`fail-under`、`fail-on`、待复核是否视为未通过）；“高级选项”折叠区（`field_map`、`required_metadata`）。
- `/runs/:id` **运行中与体检报告共用同一路由**：运行中轮询状态与步骤进度（拉取 → 规则检查 → 判官复核 x/y → 生成报告），完成后展示健康分、分类得分、问题统计（严重 / 主要 / 轻微 / 待复核）、可按类别 / 严重度 / 状态筛选的问题列表、原文片段对照与修复队列；支持导出 HTML / JSON / Markdown（`GET /api/runs/{id}/export?format=html|json|md`）。
- `/history` **历史记录**：所有体检记录（时间、数据源、判官、健康分、状态），按数据源筛选查看健康分趋势折线图，可查看或删除某条记录。

![历史记录与分数趋势](docs/images/console-history.png)

存储与环境变量：

- `KBLINT_HOME`：**Web 控制台**（`kblint serve` / Docker）的运行数据根目录，默认 `~/.kblint`；每次体检写到 `$KBLINT_HOME/runs/<run_id>/`（`report.json`、`report.html`、`fix-queue.md`），索引在 `$KBLINT_HOME/kblint.db`。Docker 镜像内默认为 `/home/kblint/.kblint`（compose 挂 `kblint-data` 卷）。命令行 `kblint check` 不使用 `KBLINT_HOME`：HTML / JSON / 修复队列写到 `--out` / `--json` / `--fix-queue`（默认当前目录），判官缓存写到当前目录 `.kblint/cache.json`。
- `KBLINT_ALLOWED_ROOTS`：Web 端允许访问的本地目录白名单，多个用系统路径分隔符分开；未设置时只有服务进程的当前工作目录。后端对 `resolve()` 后的真实路径做前缀校验，拒绝 `..` 与符号链接逃逸；Docker 默认 `/data/docs`。CLI 本机运行不受此限制。
- 其他 API：`/api/health`、`/api/runs`、`/api/runs/{id}`、`/api/runs/{id}/export`、`/api/fs/roots`、`/api/fs/list`、`/api/judge/status`、`/api/sources/test`。

> **安全提醒**：`kblint serve` 默认只监听 `127.0.0.1`，Docker Compose 默认端口也只绑定 `127.0.0.1:8000:8000`（仅本机可访问）；v0.1 **没有登录鉴权**，请不要暴露到公网。要局域网演示时再显式改成 `8000:8000` 或 `--host 0.0.0.0`（后者启动时会打印警告），并自行承担风险。

## 判官（本地 Ollama）

判官是可选的第二层检查：确定性规则先筛出候选对，本地小模型只对这些候选做复核，不做全量扫描，也不需要云端 API。

```bash
ollama pull qwen3:4b
kblint check --source ./docs --judge ollama:qwen3:4b
```

- 默认模型 `qwen3:4b`；8GB 显存可试 `qwen3:8b`（`--judge ollama:qwen3:8b`，或在配置文件的 `judge.model` 里改）。请选择对话（chat）模型（如 `qwen3:4b`、`qwen2.5-coder:7b`）；`bge-m3` 这类 embedding 模型不能当判官，Web 控制台的判官下拉会自动过滤它们。
- 服务地址：`--judge-base-url` > 配置文件 `judge.base_url` > 环境变量 `OLLAMA_BASE_URL` > `http://localhost:11434`。
- 判官处理三类候选：矛盾 / 一致（`KB-CON-001`）、同义重复（`KB-DUP-004`，仅启用判官时抽取）、多版本并存（`KB-STA-002`）的复核建议。调用 `POST /api/chat`，`format=json`、`temperature=0`，要求模型输出 `{"verdict": "conflict|consistent|unclear", "reason": ..., "suggestion": ...}`。
- 结果按（模型名 + prompt 版本 + 候选类型 + 两块文本哈希）缓存到 CLI 当前目录的 `.kblint/cache.json`（Web 端为 `$KBLINT_HOME/cache.json`），重复运行秒出；缓存键是 sha256 哈希，值为判官返回的 `verdict` / `reason` / `suggestion`，其中 `reason` 可能引用原文片段（不是存原文），同样不要公开上传，分享前先检查脱敏。
- 失败语义：启动前 `check_ready()` 发现 Ollama 不可达或模型未拉取 → 直接退出码 2，并提示 `ollama pull <model>`；扫描中单对调用失败重试 1 次仍失败 → 该候选记 `unverified`（计入 `judge_meta.pairs_failed`），继续跑；全部调用都失败（成功 0 次）→ 报告照写但退出码 2。`unclear` 保持待复核并附上判官理由。
- 待复核问题默认不拦门禁，只有加 `--fail-on-unverified` 才触发退出码 1。
- `--no-judge` 与带判官的计分差异：报告同时给出 `score`、`confirmed_penalty`、`unverified_penalty`。已确认问题按严重度扣分（critical 12 / major 4 / minor 1，按块数密度归一化、每类封顶 40）；待复核每项扣 1 分、总封顶 10 分。同一个库启用判官后，被确认的矛盾从“待复核轻扣”变为“已确认重扣”（金额 / 日期矛盾为 critical），健康分通常更低但更接近真实风险。
- `--max-candidates` 与 `--judge-max-pairs` 是两个独立上限：前者在所有模式下限制列出的候选对（截断的只计数，写入 `stats.candidate_pairs_truncated`，不产生 issue 也不扣分）；后者只限制送进判官的候选数，超出部分仍以“待复核”列出并计入 `judge_meta.pairs_unreviewed`。

## GitHub Action

复制 [`examples/workflows/kblint.yml`](examples/workflows/kblint.yml) 到你的仓库 `.github/workflows/` 即可直接使用 Action（在本仓库里可直接 `uses: ./`），核心只有一步：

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

`action.yml`（composite action，已补齐 GitHub Marketplace 所需的 `branding` 元数据）的输入项：

| 输入 | 默认值 | 说明 |
| --- | --- | --- |
| `source` | `files` | 知识库来源：`files`（本地目录 / JSONL）、`dify` 或 `qdrant` |
| `path` | `.` | 本地目录或 `chunks.jsonl` 路径（`source=files` 时使用） |
| `base-url` | 空 | Dify 服务地址（可选，CLI 默认 `http://localhost/v1`） |
| `dataset-id` | 空 | Dify 数据集 ID（`source=dify` 时必填） |
| `url` | 空 | Qdrant 服务地址（`source=qdrant` 时必填） |
| `collection` | 空 | Qdrant 集合名（`source=qdrant` 时必填） |
| `fail-under` | 空 | 最低健康分；留空不启用分数门槛 |
| `fail-on` | `critical` | 达到该严重度即失败：`critical` / `major` / `minor` / `never` |
| `fail-on-unverified` | `false` | 为 `true` 时存在待复核问题即失败 |
| `config` | 空 | `kblint.yaml` 配置文件路径（可选） |
| `judge` | 空 | 判官配置，例如 `ollama:qwen3:4b`；留空为确定性模式 |
| `judge-base-url` | 空 | Ollama 服务地址（可选） |
| `sarif` | 空 | SARIF 输出路径（可选，留给调用方的 `upload-sarif` 步骤） |

Dify 认证用环境变量 `DIFY_API_KEY`（建议放 workflow secret），不是 action 的输入项。Action 会从 GitHub Release 安装 `kblint`（不依赖 PyPI）、执行 `kblint check`、把健康分 / 已确认 / 待复核 / 严重度与分类统计写进 step summary，并把 `kblint-report.html`、`report.json`、`fix-queue.md` 与可选的 SARIF 作为 artifact 上传。

> 注意：`path`（默认 `.`）与 `fail-on`（默认 `critical`）的非空默认值会显式传给 CLI，从而覆盖 `config` 文件里的 `source.path` / `thresholds.fail_on`。使用 `config` 时，请在 `with` 里显式写出与配置一致的值。

GitHub 托管 runner 没有 GPU，**CI 默认跑确定性模式**：7 类确定性规则照常门禁，矛盾候选以“待复核”出现在 step summary；要用判官请放在本地或自托管 runner（`judge: ollama:qwen3:4b` + `judge-base-url`）。`sarif` 输出可接 GitHub Code Scanning。

## 实测数据

<!-- metrics:start -->
### 确定性规则（precision / recall）

| 运行 | Issues | Defects | Precision | Recall |
| --- | ---: | ---: | ---: | ---: |
| dirty / 文档 | 92 | 92 | 1.000 | 1.000 |
| dirty / chunks.jsonl | 12 | 12 | 1.000 | 1.000 |
| dirty / 类 Dify 切块器 | 3 | 3 | 1.000 | 1.000 |
| mixed / 文档 | 10 | 11 | 1.000 | 1.000 |
| clean / 文档 | 0 | 0 | 1.000 | 1.000 |

dirty / 文档 按类明细：

| 类别 | Issues | Defects | Precision | Recall |
| --- | ---: | ---: | ---: | ---: |
| duplicate 重复 | 14 | 14 | 1.000 | 1.000 |
| stale 过期 | 12 | 12 | 1.000 | 1.000 |
| noise 编码噪声 | 36 | 36 | 1.000 | 1.000 |
| metadata 缺失元数据 | 10 | 10 | 1.000 | 1.000 |
| sensitive 敏感信息 | 10 | 10 | 1.000 | 1.000 |
| conflict 矛盾候选 | 10 | 10 | 1.000 | 1.000 |

### 判官（本地 Ollama）

判官实测尚未在本机完成：尚未用本地 Ollama 在标注候选对上跑完评测，因此不展示判官准确率数字。复现命令：

```bash
python eval/run_judge_eval.py --models qwen3:4b
```

### 规模评测（200 篇文档 / 1000 块，基准日 2026-12-22）

| 模式 | 耗时(秒) | 健康分 | 已确认 | 待复核 | judge 调用次数 | 峰值显存(MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 未启用判官 | 1.7 | 94 | 9 | 5 | — | — |

带判官规模实测尚未在本机完成：需要本地 Ollama 与已拉取的模型。复现命令：

```bash
python eval/run_scale_eval.py --judge-model qwen3:4b
```

> 以上为自建合成集（`eval/goldset`）实测结果，非第三方基准；评测方法、指标口径与局限见 [eval/README.md](eval/README.md)。
<!-- metrics:end -->

### 方法

- 基准日 **2026-12-22**；三套自建合成知识库 `eval/goldset`（`clean` / `dirty` / `mixed`）与 120 对作者标注候选对 `eval/pairs/labeled.jsonl`（60 `conflict` + 60 `paraphrase`）。
- 确定性规则：`python eval/run_rules_eval.py`，对照 `defects.json` 中的注入缺陷计算 precision / recall，结果写入 `eval/results/rules.json`。
- 判官：`python eval/run_judge_eval.py --models qwen3:4b`（脚本默认 `qwen3:4b,qwen3:8b`），在 120 对标注候选上计算 accuracy / precision / recall，结果写入 `eval/results/judge.json`。
- 规模：`python eval/run_scale_eval.py` 测 200 篇文档 / 1000 块的无判官耗时；`python eval/run_scale_eval.py --judge-model qwen3:4b` 追加带判官耗时、judge 调用次数与 `nvidia-smi` 采样峰值显存，结果写入 `eval/results/scale.json`。
- 上表为自建合成集、非第三方基准；数据集构成、指标口径与局限见 [eval/README.md](eval/README.md)。

## 与同类工具对比

| 工具 | 定位 | 语言 | 判官 | 连接器 | 切块断裂 | 修复队列 | Web / Docker | CI 门禁 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **KB Lint** | RAG 知识库本体质量体检 + CI 门禁 | 中文文档 / 中文报告 | 本地 Ollama（`qwen3:4b` / `qwen3:8b`）复核矛盾、同义重复、多版本 | 本地目录 / `chunks.jsonl`、Dify、Qdrant | 有（`KB-CHK-001`~`004`） | 有（`re-ingest` / `re-chunk` / `delete` / `review`） | Web 控制台 + 一键 Docker Compose | GitHub Action + SARIF + 退出码门禁 |
| [sumankrsh/rag-index-audit](https://github.com/sumankrsh/rag-index-audit) | 知识库索引体检 + 评分 + CI 门禁 | 英文 | 无（离线确定性，明确不做语义矛盾） | 文件夹 / JSONL | 无 | 无 | 无 | 有（`--fail-on` / `--min-score` + SARIF） |
| [karthikcsq/doclint](https://github.com/karthikcsq/doclint) | 冲突 / 不完整 / 漂移检查（Alpha） | 英文 | 可选 LLM 验证 | 无 Dify / Qdrant | 无 | 无 | 无 | CLI 为主 |
| [ragas](https://github.com/explodinggradients/ragas) | RAG 答案质量评测（faithfulness 等） | 英文为主 | LLM-as-judge（多为云端） | 无知识库连接器 | 不查 | 无 | Web dashboard | 评答案，不体检知识库本体 |
| [deepeval](https://github.com/confident-ai/deepeval) | LLM 应用评测框架（单测式） | 英文为主 | LLM-as-judge / 指标 | 无知识库连接器 | 不查 | 无 | Web / 实验追踪 | pytest 式评测，评答案不评库 |

star 数于 2026-12-22 通过 GitHub API 复核（`explodinggradients/ragas` 已重定向到 `vibrantlabsai/ragas`）：rag-index-audit **0★**、doclint **1★**、ragas **16,665★**、deepeval **20,399★**。

和其他工具的差异：本地 Qwen 判官（语义矛盾 / 过期复核）、Dify / Qdrant 直连、中文文档与切块断裂规则、修复队列、Web 控制台 + 一键 Docker。已吸收 rag-index-audit 的敏感信息检查（中文：手机号 / 身份证 / 银行卡 / 邮箱）、生命周期字段、规则编号与 `disable` / `severity` 覆写、SARIF，检索日志放 v0.2；doclint 的语义候选召回（Ollama embedding）、断链 / 空承诺章节、按内容哈希增量缓存放 v0.2；ragas / deepeval 的答案评测、幻觉检测与知识图谱不吸收（非目标）。

## 隐私与安全

- **报告、导出与修复队列会包含知识库原文片段**（包括敏感值的上下文），**请勿公开上传**到公开 Issue、截图或示例仓库；分享前先脱敏或打码。判官缓存（CLI 为当前目录 `.kblint/cache.json`，Web 端为 `$KBLINT_HOME/cache.json`）的键是 sha256 哈希、值为判官返回的 `verdict` / `reason` / `suggestion`，其中 `reason` 可能引用原文片段，同样不要公开上传，分享前先检查脱敏。
- 敏感信息类规则只在高置信时报告（身份证校验位 / 银行卡 Luhn），报告与导出里的敏感值已脱敏（如 `138****1234`）；但片段上下文仍是原文，仍可能反推出信息。
- 数据全程本地：没有云端 API 调用；判官只连你指定的本地 Ollama；不存向量、不上传知识库。
- Dify 等 API key 只在请求内存 / 环境变量（`DIFY_API_KEY`）里使用，不写库、不写日志、不进报告。
- Web 控制台（`kblint serve`）默认只监听 `127.0.0.1`，Docker Compose 端口默认也只绑定 `127.0.0.1:8000:8000`，**v0.1 没有登录鉴权，不要暴露到公网**；`--host 0.0.0.0` 或将 compose 改为 `8000:8000` 仅用于局域网演示并自行承担风险（前者会打印警告）。本地目录访问受 `KBLINT_ALLOWED_ROOTS` 白名单与真实路径前缀校验限制，拒绝 `..` 与符号链接逃逸。
- Web 控制台（`kblint serve` / Docker）的运行数据（报告文件与 SQLite 索引）保存在 `KBLINT_HOME`（默认 `~/.kblint`）；命令行 `kblint check` 的报告默认写到当前目录（`--out` / `--json` / `--fix-queue`），判官缓存写到当前目录 `.kblint/cache.json`。共享机器上请留意这些目录的读取权限。

## 需求验证与内测

验证状态与内测参与方式：[docs/launch/validation.md](docs/launch/validation.md)

## English

English documentation: [README.en.md](README.en.md)

## License

MIT，见 [LICENSE](LICENSE)。
