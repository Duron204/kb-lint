# KB Lint

[English](README.en.md)

[![CI](https://github.com/Duron204/kb-lint/actions/workflows/ci.yml/badge.svg)](https://github.com/Duron204/kb-lint/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/GHCR-ghcr.io%2Fduron204%2Fkb--lint-blue?logo=docker&logoColor=white)](https://github.com/Duron204/kb-lint/pkgs/container/kb-lint)

同一家公司的知识库里，躺着两份《差旅报销制度》：2024 版写着「住宿报销上限 800 元/晚」，报销申请须在出差结束后 15 个工作日内提交；2025 版把上限提到 1500 元/晚，时限放宽到 30 日内，并自 2025 年 2 月 1 日起施行。

对员工来说，这是新旧制度并存；对 RAG 知识库来说，这是两个都会被检索到的文档块。有人问 AI 客服「出差住宿一晚最多能报多少」，这次检索到 2024 版就答 800 元，下次检索到 2025 版就答 1500 元——检索没坏，模型也没坏，是知识库本身脏了。如果没人先扫一遍库，这种矛盾会一直藏在分块和检索索引里，直到用户发现同一个问题有两个答案。

KB Lint 是给这种知识库做「体检」的本地工具：它不改你的文档，只把重复、过期、互相矛盾、被切碎、带敏感信息的内容找出来，给出 0–100 健康分、中文体检报告和可执行的修复队列，也能接进 CI 当门禁。基础检查全部是确定性规则，不需要大模型，也不调用云端 API；只需一条 Docker Compose 命令即可启动，自带 Web 控制台与内置示例库。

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

基础检查（7 类确定性规则）开箱即用，不必先装模型；想让判官复核矛盾、同义重复和多版本并存，再接本机 Ollama（默认 `qwen3:4b`，显存允许可用 `qwen3:8b`），数据全程留在本机。输入支持本地目录 / `chunks.jsonl`、Dify 知识库和 Qdrant 集合；可以用 Web 控制台，也可以 `docker compose exec kblint kblint ...` 在容器内用命令行跑。

## 30 秒体验

需要 Docker Desktop（Windows / macOS）或 Docker Engine + Compose v2，无需安装 Python 或 Node：

```bash
docker compose up -d
# 打开 http://localhost:8000 → 新建体检 → 点击“填入示例 dirty-kb 体验” → 开始体检
```

`examples/dirty-kb` 已只读挂载为容器内 `/demo/dirty-kb`（独立于你的知识库目录），启动后即可直接体验示例知识库，不需要先复制文件；控制台会自动识别它并在新建页提供“填入示例”按钮。

![新建体检](docs/images/console-new-run.png)

`docker-compose.yml` 把宿主机 `./kb` 只读挂载到容器内 `/data/docs`（`${KBLINT_DOCS_DIR:-./kb}:/data/docs:ro`），并设置 `KBLINT_ALLOWED_ROOTS=${KBLINT_ALLOWED_ROOTS:-/data/docs:/demo}`（`/demo` 仅放内置示例），所以 Web 控制台里只能看到这两个目录（Windows + Docker Desktop 同样适用）。端口默认绑定 `127.0.0.1:${KBLINT_PORT:-8000}:8000`（仅本机可访问）。

想体检自己的知识库：把 `.md` / `.txt` 文档放进 `./kb/`（默认已在 `.gitignore` 中，不会被误提交）。也可以把 `.env.example` 复制为 `.env` 按需修改，无需编辑 `docker-compose.yml`：

```bash
cp .env.example .env
# 编辑 .env：KBLINT_PORT=8080（端口冲突时）、KBLINT_DOCS_DIR=/path/to/my-kb（自定义知识库目录）等
docker compose up -d
```

如需同时挂载多个容器内目录，在 `docker-compose.yml` 的 `volumes` 里各自挂载，并把 `KBLINT_ALLOWED_ROOTS` 设为容器内路径、用英文冒号 `:` 分隔（该变量在 Linux 容器内解析，与宿主机是 Windows 还是 Linux 无关）：

```yaml
volumes:
  - ./kb-a:/data/a:ro
  - ./kb-b:/data/b:ro
environment:
  KBLINT_ALLOWED_ROOTS: /data/a:/data/b
```

默认不接判官也能跑（确定性模式）；要启用本机或容器里的 Ollama 判官，见[部署与数据](#部署与数据)里的三种接法。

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

## 部署与数据

### 目录与数据卷

| 宿主机 | 容器内 | 用途 |
| --- | --- | --- |
| `./kb/`（可用 `.env` 的 `KBLINT_DOCS_DIR` 覆盖） | `/data/docs`（只读） | 要体检的知识库：放入 `.md` / `.txt` 文档，或放 `chunks.jsonl`；默认在 `.gitignore` 中 |
| `./examples/dirty-kb/` | `/demo/dirty-kb`（只读） | 内置示例知识库，用于 30 秒体验（独立于 `/data/docs`，不会混进自有知识库） |
| `./out/`（可用 `KBLINT_OUT_DIR` 覆盖） | `/out` | 容器内 CLI 的默认工作目录与报告输出目录 |
| 命名卷 `kblint-data` | `/home/kblint/.kblint` | Web 控制台的运行记录、SQLite 索引与判官缓存（`KBLINT_HOME`） |
| 命名卷 `ollama` | `/root/.ollama` | 仅 `--profile ollama` 时保存容器内 Ollama 模型 |

### 环境变量

在仓库根目录执行 `cp .env.example .env` 后，`docker compose` 会自动读取 `.env`，`up` / `run` / `exec` 都使用同一份配置（不必每次在命令行前临时设置变量）。常用变量：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `KBLINT_PORT` | `8000` | 宿主机访问 Web 控制台的端口（仍只绑定 `127.0.0.1`） |
| `KBLINT_DOCS_DIR` | `./kb` | 挂载到容器 `/data/docs` 的宿主机知识库目录 |
| `KBLINT_OUT_DIR` | `./out` | 挂载到容器 `/out` 的宿主机输出目录 |
| `KBLINT_TAG` | `latest` | GHCR 镜像 tag（升级预构建镜像时使用） |
| `KBLINT_UID` / `KBLINT_GID` | `1000` | 镜像内运行用户的 uid/gid；Linux 上先运行 `id -u` / `id -g` 取得**数字**再填入 `.env` 后重建（`.env` 不会展开 `$(id -u)`） |
| `KBLINT_ALLOWED_ROOTS` | `/data/docs:/demo` | Web 控制台允许访问的容器内目录白名单；多个用英文冒号 `:` 分隔（容器内路径，不是宿主机路径） |
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` | 判官服务地址；纯容器 Ollama 时设为 `http://ollama:11434` |
| `DIFY_API_KEY` | 空 | Dify 连接器 API key；也可在 Web 控制台表单里临时填写，优先使用表单值 |
| `KBLINT_HOME` | 镜像内 `/home/kblint/.kblint` | Web 控制台数据目录；对应 `kblint-data` 卷 |
| `KBLINT_ALLOWED_HOSTS` | `localhost,127.0.0.1,::1` | 允许访问 Web API 的 Host 白名单（逗号分隔）；仅当通过自定义域名访问时才需要追加，HTTP/HTTPS 的写请求还会校验 Origin 与 Host 同源 |

判官（Ollama）三种接法：

1. **复用本机 Ollama（Windows / macOS 推荐，直接用 GPU）**：`docker-compose.yml` 已配好 `OLLAMA_BASE_URL=${OLLAMA_BASE_URL:-http://host.docker.internal:11434}`，并通过 `extra_hosts` 把 `host.docker.internal` 映射到宿主机。Docker Desktop（Windows / macOS）通常可直接访问本机 Ollama，**无需修改 `OLLAMA_HOST`**；Linux Docker Engine 下如果控制台判官状态显示连不上，先设置 `OLLAMA_HOST=0.0.0.0` 重启 Ollama（Windows 请写入系统环境变量后重启 Ollama Desktop，PowerShell 里的 `$env:OLLAMA_HOST="0.0.0.0"` 只对当前会话有效）。然后在宿主机拉取模型：

   ```bash
   ollama pull qwen3:4b
   ```

   Linux 上设置 `OLLAMA_HOST=0.0.0.0` 会让本机 Ollama 监听所有网卡，请只在可信网络中这样配置。
2. **纯容器 Ollama**：在 `.env` 中写入 `OLLAMA_BASE_URL=http://ollama:11434`（或先在 PowerShell 执行 `$env:OLLAMA_BASE_URL="http://ollama:11434"`），然后启动并等待 Ollama 健康检查就绪：

   ```bash
   docker compose --profile ollama up -d --wait
   docker compose exec ollama ollama pull qwen3:4b
   ```

   `kblint` 服务通过 `depends_on`（`condition: service_healthy`, `required: false`）等待 Ollama 就绪；之后直接运行 `docker compose run --rm kblint ...` 也会从 `.env` 继承同一个 `OLLAMA_BASE_URL`。注意 `docker compose down -v` 会连同 `ollama` 卷里的模型一起删除。Linux + NVIDIA 的 GPU 预留、Windows 的 Docker GPU（WSL2 + NVIDIA Container Toolkit）属于可选进阶配置。
3. **不接判官（确定性模式）**：直接 `docker compose up -d` 即可，7 类确定性规则照常工作，矛盾候选以“待复核”列在报告里。

### 启动、升级与清理

```bash
docker compose up -d --wait          # 一键启动并等待健康检查；本地没有镜像时按 compose 构建
docker compose up -d --build --wait  # 改了本地代码后强制重建镜像
docker compose pull                  # 拉取 GHCR 上的预构建镜像（发布新版本后）
docker compose up -d --no-build --wait  # 用刚拉取的镜像重建容器
docker compose --profile ollama up -d --wait  # 同时启动容器内 Ollama 判官
docker compose logs -f kblint        # 查看日志
docker compose down                  # 停止并移除容器，保留数据卷
docker compose down -v               # 连同 kblint-data 与 ollama 卷一起删除（会清空历史记录、判官缓存与模型）
```

镜像为 `ghcr.io/duron204/kb-lint:${KBLINT_TAG:-latest}`（发布时同时提供 `linux/amd64` 与 `linux/arm64`，GHCR 上的版本 tag **不带 `v` 前缀**，例如 `0.2.0`），以非 root 用户 `kblint` 运行（默认 UID/GID 1000，可用 `.env` 的 `KBLINT_UID` / `KBLINT_GID` 在重建时调整），并内置 `HEALTHCHECK`（`/api/health`）。

- **固定版本与回滚**：在 `.env` 写入 `KBLINT_TAG=0.2.0`（不要写 `v0.2.0`），然后：

  ```bash
  docker compose pull
  docker compose up -d --no-build --wait
  ```

  回滚到旧版本同理：改回旧的 `KBLINT_TAG` 后重新 `pull` 与 `up -d --no-build --wait`。纯容器 Ollama 模式请使用 `docker compose --profile ollama down` / `--profile ollama down -v` 确保连同 ollama 服务一起停止或清理。

- **备份与恢复 `kblint-data` 卷**（包含运行记录、报告与判官缓存，报告可能含知识库原文片段，请妥善保存）：

  ```bash
  # 查看卷名（通常是 <compose 项目名>_kblint-data）；备份前先停服务保证 SQLite 一致
  docker volume ls | grep kblint-data
  docker compose stop kblint
  docker run --rm -v <卷名>:/data -v "$PWD":/backup alpine tar czf /backup/kblint-data-backup.tgz -C /data .
  docker compose start kblint
  # 恢复：停服务后用同一卷挂载解压（Windows Git Bash 请在 docker run 前加 MSYS_NO_PATHCONV=1）
  docker compose stop kblint
  docker run --rm -v <卷名>:/data -v "$PWD":/backup alpine sh -c "rm -rf /data/* && tar xzf /backup/kblint-data-backup.tgz -C /data"
  docker compose start kblint
  ```

  恢复后如遇权限错误，用下文的 `chown` 命令把卷内文件属主改为容器用户 UID/GID。

- **旧数据卷权限迁移**：如果从旧镜像升级后出现 SQLite / 缓存写入失败（旧镜像用户 UID 与新镜像的 1000 不一致），执行一次：

  ```bash
  docker compose run --rm --user root --entrypoint chown kblint -R 1000:1000 /home/kblint/.kblint
  ```

  如果把 `KBLINT_UID` / `KBLINT_GID` 改成了宿主用户的新数字，已有 `kblint-data` 卷也需要按新 UID:GID 做同样的 `chown`（例如 `1001:1001`）。

- 如果绕过 compose 直接 `docker run`，在 Windows Git Bash（MSYS）下请加 `MSYS_NO_PATHCONV=1`，避免 `-e KBLINT_ALLOWED_ROOTS=/data/docs` 被改写成宿主机路径。

## 容器内命令行

镜像入口是 `kblint`，通过 `docker compose run --rm` 可以在同一个只读挂载与判官配置下使用 CLI，输出默认写到容器 `/out`（即宿主机 `./out/`）：

```bash
# 查看帮助与版本
docker compose run --rm kblint --help
docker compose run --rm kblint version

# 对示例知识库跑一次体检（门禁设置为不因默认问题失败）
docker compose run --rm kblint check --source /demo/dirty-kb --fail-on never

# 体检自己的知识库并指定输出文件
docker compose run --rm kblint check --source /data/docs \
  --out /out/kblint-report.html --json /out/report.json \
  --fix-queue /out/fix-queue.md --sarif /out/kblint.sarif

# 生成配置文件（写到 ./out/kblint.yaml），编辑后再用 --config 读取
docker compose run --rm kblint init
docker compose run --rm kblint check --source /data/docs --config /out/kblint.yaml
```

> **`run` 与 `exec` 的区别**：镜像的 `ENTRYPOINT` 是 `kblint`。`docker compose run --rm kblint check ...` 会经过入口，不要再写一遍 `kblint`；`docker compose exec kblint kblint check ...` 不经过入口，需要显式写 `kblint`（且要求容器已在运行）。
>
> **Windows 路径**：PowerShell / CMD 可直接运行上面的命令。使用 Git Bash（MSYS）时，`--source /data/docs`、`--out /out/...`、`--config /out/kblint.yaml` 这类容器内绝对路径会被 MSYS 改写，需加 `MSYS_NO_PATHCONV=1` 前缀，例如：
>
> ```bash
> MSYS_NO_PATHCONV=1 docker compose run --rm kblint check --source /demo/dirty-kb --fail-on never --out /out/kblint-report.html
> ```
>
> **Linux 权限**：容器内进程默认以 UID 1000 运行，`./out` 需对其可写。如果宿主用户不是 1000，先执行 `id -u` 与 `id -g` 得到数字，填入 `.env` 的 `KBLINT_UID` 与 `KBLINT_GID`，再执行 `docker compose up -d --build --wait` 重建镜像；也可以临时执行 `mkdir -p out && sudo chown -R 1000:1000 out`，或给单次 `docker compose run` 加 `--user "$(id -u):$(id -g)"`（`$(...)` 写在 shell 命令里才会被展开，不要写进 `.env`）。（Docker Desktop for Windows / macOS 无需处理。）

常用选项（全部以 `docker compose run --rm kblint check --help` 为准）：

| 选项 | 说明 |
| --- | --- |
| `--source` | 容器内本地目录 / `chunks.jsonl` 路径，或关键字 `dify` / `qdrant`（默认读配置或当前目录） |
| `--base-url`、`--dataset-id`、`--api-key` | Dify 源：服务地址（默认 `http://localhost/v1`）、数据集 ID、API key |
| `--url`、`--collection` | Qdrant 源：服务地址与集合名 |
| `--judge` | `ollama:<model>` 或 `none`；不写且配置无 `judge` 段时为确定性模式 |
| `--no-judge` | 强制禁用判官，只跑确定性规则 |
| `--judge-base-url` | Ollama 服务地址（默认 `OLLAMA_BASE_URL` 或 `http://localhost:11434`） |
| `--out`、`--json`、`--fix-queue` | HTML 报告、JSON 报告、修复队列输出路径（默认写到当前目录 `/out` 下的 `kblint-report.html`、`report.json`、`fix-queue.md`） |
| `--sarif` | 可选：SARIF 2.1.0 报告输出路径 |
| `--fail-under` | 健康分低于该值即退出 1（默认不启用） |
| `--fail-on` | `critical` / `major` / `minor` / `never`，存在不低于该严重度的已确认问题即退出 1（默认 `critical`） |
| `--fail-on-unverified` / `--no-fail-on-unverified` | 是否把待复核问题算作门禁失败（默认关） |
| `--allow-empty` | 空知识库（0 篇文档）时默认门禁失败（`fail_on_empty`）；加此项可放行 |
| `--max-candidates` | 最多列出多少对候选（默认取自配置，`kblint.example.yaml` 为 200），所有模式都生效；超出的只计数不列出 |
| `--judge-max-pairs` | 最多送多少对候选给判官复核（默认 100）；超出的保持待复核 |
| `--config` | 配置文件路径（默认当前目录的 `kblint.yaml`） |

**退出码**：

| 退出码 | 含义 |
| ---: | --- |
| 0 | 通过：未触发门禁（`kblint init` 成功也返回 0） |
| 1 | 门禁未过：存在不低于 `--fail-on` 严重度的已确认问题、健康分低于 `--fail-under`、`--fail-on-unverified` 且存在待复核问题、知识库为空（0 篇文档，`fail_on_empty` 默认开启，可用 `--allow-empty` 或 `thresholds.fail_on_empty: false` 关闭）；`kblint init` 目标文件已存在时也返回 1 |
| 2 | 配置 / 连接器 / 判官错误：配置或来源非法、判官不可用（Ollama 没起或模型未拉取）、判官调用全部失败、报告写出失败 |

## 配置

`kblint init` 会在 `/out/kblint.yaml`（宿主机 `./out/kblint.yaml`）生成示例配置；也可以直接复制仓库里的 [`kblint.example.yaml`](kblint.example.yaml)。未指定 `--config` 时，当前目录存在 `kblint.yaml` 就读取，否则使用默认值；配置里出现未知字段会报配置错误（退出码 2）。命令行显式传入的阈值与来源参数优先于配置文件。

| 配置段 | 字段与默认值 | 说明 |
| --- | --- | --- |
| `source` | `type: files`、`path: .`；可选 `base_url`、`dataset_id`、`api_key_env: DIFY_API_KEY`、`url`、`collection`、`text_field: page_content`、`field_map: {}`、`required_metadata: []` | 知识库来源：`files` 本地目录或 `chunks.jsonl`、`dify` 知识库、`qdrant` 集合；`field_map`（Qdrant payload 字段别名映射）与 `required_metadata`（在默认检查集合上追加必填元数据字段） |
| `judge` | 默认关闭（示例中注释掉）；启用后 `provider: ollama`（当前仅支持 ollama）、`model: qwen3:4b`、`base_url: http://localhost:11434`、`max_pairs: 100` | 本地 Ollama 判官；不写这一段即确定性模式 |
| `thresholds` | `fail_under: null`、`fail_on: critical`、`fail_on_unverified: false`、`fail_on_empty: true` | 离线门禁阈值（与命令行同名参数含义一致）；`fail_on_empty: false` 等价于命令行 `--allow-empty` |
| `rules` | `chunk_max_chars: 500`、`chunk_overlap: 50`、`stale_max_age_days: 365`、`near_duplicate_threshold: 0.8`、`paraphrase_min_similarity: 0.55` | 规则阈值；未在示例中列出的规则参数也有默认值：`min_duplicate_chars: 20`、`tiny_chunk_chars: 30`、`huge_chunk_chars: 1500`、`garbage_ratio_minor: 0.02`、`garbage_ratio_major: 0.10`、`boilerplate_min_docs: 3`、`boilerplate_doc_ratio: 0.4` |
| `max_candidates` | `200` | 单次检查最多列出的候选对数（所有模式生效） |
| `disable` | `[]` | 要关闭的规则编号列表，例如 `["KB-NOI-003"]` |
| `severity` | `{}` | 按规则编号覆盖严重度，例如 `{KB-DUP-001: minor}` |

`files` 源递归扫描目录时会自动跳过隐藏目录（如 `.git`、`.venv`）以及 `node_modules`、`venv`、`__pycache__` 等依赖目录；`source.path: .` 表示当前目录下剩余的 `.md` / `.txt` 文档（顶层有 `chunks.jsonl` 时优先按 jsonl 读取）。容器内使用时，`source.path` 应写容器路径（如 `/data/docs` 或 `/demo/dirty-kb`），而不是宿主机路径。

## Web 控制台

`docker compose up -d` 后打开 `http://localhost:8000`。控制台是 FastAPI + Vue3 SPA，三个页面：新建、运行与报告（共用 `/runs/:id`）、历史：

- `/` **新建体检**：数据源三选一（本地目录 / Dify 知识库 / Qdrant 集合），可“测试连接”；从 `KBLINT_ALLOWED_ROOTS` 白名单里选根目录、填相对路径；判官下拉（无判官 / 检测到的对话模型）；阈值（`fail-under`、`fail-on`、待复核是否视为未通过、空知识库是否视为未通过）；“高级选项”折叠区（`field_map`、`required_metadata`）。
- `/runs/:id` **运行中与体检报告共用同一路由**：运行中轮询状态与步骤进度（拉取 → 规则检查 → 判官复核 x/y → 生成报告），完成后展示健康分、分类得分、已确认 / 待复核分开的问题统计、门禁未通过原因、可按关键词 / 类别 / 严重度 / 状态筛选的问题列表、原文片段对照与修复队列；支持导出 HTML / JSON / Markdown（`GET /api/runs/{id}/export?format=html|json|md`）。
- `/history` **历史记录**：所有体检记录（时间、数据源、判官、健康分、状态），按数据源筛选查看健康分趋势折线图，可查看或删除某条记录；有运行中的记录时自动刷新，也可手动刷新。

![历史记录与分数趋势](docs/images/console-history.png)

存储与环境变量：

- `KBLINT_HOME`：Web 控制台的运行数据根目录，容器内默认 `/home/kblint/.kblint`（compose 挂 `kblint-data` 卷）；每次体检写到 `$KBLINT_HOME/runs/<run_id>/`（`report.json`、`report.html`、`fix-queue.md`），索引在 `$KBLINT_HOME/kblint.db`。容器内 CLI 不使用 `KBLINT_HOME`：HTML / JSON / 修复队列写到 `--out` / `--json` / `--fix-queue`（默认当前目录 `/out`），判官缓存写到当前目录 `.kblint/cache.json`。
- `KBLINT_ALLOWED_ROOTS`：Web 端允许访问的目录白名单，多个用英文冒号 `:` 分隔（容器内路径）；后端对 `resolve()` 后的真实路径做前缀校验，拒绝 `..` 与符号链接逃逸；compose 默认 `/data/docs:/demo`（`/demo` 仅放内置示例，`/data/docs` 对应宿主机 `./kb`）。根目录缺失或不可读时，新建页会直接给出提示，服务启动日志也会打印警告。
- 其他 API：`/api/health`、`/api/runs`、`/api/runs/{id}`、`/api/runs/{id}/export`、`/api/fs/roots`、`/api/fs/list`、`/api/judge/status`、`/api/sources/test`。

> **安全提醒**：`kblint serve` 在容器内监听 `0.0.0.0:8000`，但 Docker Compose 默认只把端口发布到宿主机 `127.0.0.1:8000:8000`（仅本机可访问）；镜像内**没有登录鉴权**，请不要把端口改为 `8000:8000` 或暴露到公网。

## 判官（本地 Ollama）

判官是可选的第二层检查：确定性规则先筛出候选对，本地小模型只对这些候选做复核，不做全量扫描，也不需要云端 API。

```bash
# 本机 Ollama：在宿主机拉取模型；纯容器 Ollama 用 docker compose exec ollama ollama pull qwen3:4b
ollama pull qwen3:4b
docker compose run --rm kblint check --source /data/docs --judge ollama:qwen3:4b
```

- 默认模型 `qwen3:4b`；8GB 显存可试 `qwen3:8b`（`--judge ollama:qwen3:8b`，或在配置文件的 `judge.model` 里改）。请选择对话（chat）模型（如 `qwen3:4b`、`qwen2.5-coder:7b`）；`bge-m3` 这类 embedding 模型不能当判官，Web 控制台的判官下拉会自动过滤它们。
- 服务地址：`--judge-base-url` > 配置文件 `judge.base_url` > 环境变量 `OLLAMA_BASE_URL` > `http://localhost:11434`。容器内默认 `OLLAMA_BASE_URL=http://host.docker.internal:11434`，指向宿主机 Ollama。
- 判官处理三类候选：矛盾 / 一致（`KB-CON-001`）、同义重复（`KB-DUP-004`，仅启用判官时抽取）、多版本并存（`KB-STA-002`）的复核建议。调用 `POST /api/chat`，`format=json`、`temperature=0`，要求模型输出 `{"verdict": "conflict|consistent|unclear", "reason": ..., "suggestion": ...}`。
- 结果按（模型名 + prompt 版本 + 候选类型 + 两块文本哈希）缓存到 CLI 当前目录的 `.kblint/cache.json`（Web 端为 `$KBLINT_HOME/cache.json`），重复运行秒出；缓存键是 sha256 哈希，值为判官返回的 `verdict` / `reason` / `suggestion`，其中 `reason` 可能引用原文片段（不是存原文），同样不要公开上传，分享前先检查脱敏。
- 失败语义：启动前 `check_ready()` 发现 Ollama 不可达或模型未拉取 → 直接退出码 2，并提示 `ollama pull <model>`；扫描中单对调用失败重试 1 次仍失败 → 该候选记 `unverified`（计入 `judge_meta.pairs_failed`），继续跑；全部调用都失败（成功 0 次）→ 报告照写但退出码 2。`unclear` 保持待复核并附上判官理由。
- 待复核问题默认不拦门禁，只有加 `--fail-on-unverified` 才触发退出码 1。
- `--no-judge` 与带判官的计分差异：报告同时给出 `score`、`confirmed_penalty`、`unverified_penalty`。已确认问题按严重度扣分（critical 12 / major 4 / minor 1，按 `max(块数, 文档数, 1)` 归一化，每类封顶 40），并为每类设置最低扣分（critical 2 / major 1 / minor 0.25），避免少量严重问题被大量干净块稀释；待复核每项扣 1 分、总封顶 10 分。同一个库启用判官后，被确认的矛盾从“待复核轻扣”变为“已确认重扣”（金额 / 日期矛盾为 critical），健康分通常更低但更接近真实风险。
- `--max-candidates` 与 `--judge-max-pairs` 是两个独立上限：前者在所有模式下限制列出的候选对（截断的只计数，写入 `stats.candidate_pairs_truncated`，不产生 issue 也不扣分）；后者只限制送进判官的候选数，超出部分仍以“待复核”列出并计入 `judge_meta.pairs_unreviewed`。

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

| 模型 | 对数 | Accuracy | Precision | Recall | Unclear | Failed | 耗时(秒) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| qwen2.5-coder:7b | 120 | 0.400 | 0.821 | 0.533 | 37 | 0 | 430.6 |

### 规模评测（200 篇文档 / 1000 块，基准日 2026-12-22）

| 模式 | 耗时(秒) | 健康分 | 已确认 | 待复核 | judge 调用次数 | 峰值显存(MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 未启用判官 | 2.0 | 86 | 9 | 5 | — | — |

带判官规模实测尚未在本机完成：需要本地 Ollama 与已拉取的模型。复现命令：

```bash
python eval/run_scale_eval.py --judge-model qwen3:4b
```

> 以上为自建合成集（`eval/goldset`）实测结果，非第三方基准；评测方法、指标口径与局限见 [eval/README.md](eval/README.md)。
<!-- metrics:end -->

### 方法

- 基准日 **2026-12-22**；三套自建合成知识库 `eval/goldset`（`clean` / `dirty` / `mixed`）与 120 对作者标注候选对 `eval/pairs/labeled.jsonl`（60 `conflict` + 60 `paraphrase`）。
- 确定性规则：`python eval/run_rules_eval.py`，对照 `defects.json` 中的注入缺陷计算 precision / recall，结果写入 `eval/results/rules.json`。
- 判官：`python eval/run_judge_eval.py --models qwen2.5-coder:7b`（结果见上表）在 120 对标注候选上计算 accuracy / precision / recall，结果写入 `eval/results/judge.json`。本机未安装默认的 `qwen3:4b` / `qwen3:8b`，因此实测用的是已拉取的 `qwen2.5-coder:7b`：`conflict` 子集 accuracy 0.767 / recall 1.000，但 `paraphrase` 子集大量输出 `unclear`（accuracy 0.033，29/60 为 unclear），拉低总体 accuracy 到 0.400。代码模型不擅长同义重复判定，换成对话型模型（如 `qwen3:4b`）后应重跑并以新结果为准。
- 规模：`python eval/run_scale_eval.py` 测 200 篇文档 / 1000 块的无判官耗时；`python eval/run_scale_eval.py --judge-model qwen3:4b` 追加带判官耗时、judge 调用次数与 `nvidia-smi` 采样峰值显存，结果写入 `eval/results/scale.json`。
- 上表为自建合成集、非第三方基准；数据集构成、指标口径与局限见 [eval/README.md](eval/README.md)。

## 与同类工具对比

| 工具 | 定位 | 语言 | 判官 | 连接器 | 切块断裂 | 修复队列 | Web / Docker | CI 门禁 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **KB Lint** | RAG 知识库本体质量体检 + CI 门禁 | 中文文档 / 中文报告 | 本地 Ollama（`qwen3:4b` / `qwen3:8b`）复核矛盾、同义重复、多版本 | 本地目录 / `chunks.jsonl`、Dify、Qdrant | 有（`KB-CHK-001`~`004`） | 有（`re-ingest` / `re-chunk` / `delete` / `review`） | Web 控制台 + 一键 Docker Compose | 容器内 CLI + SARIF + 退出码门禁 |
| [sumankrsh/rag-index-audit](https://github.com/sumankrsh/rag-index-audit) | 知识库索引体检 + 评分 + CI 门禁 | 英文 | 无（离线确定性，明确不做语义矛盾） | 文件夹 / JSONL | 无 | 无 | 无 | 有（`--fail-on` / `--min-score` + SARIF） |
| [karthikcsq/doclint](https://github.com/karthikcsq/doclint) | 冲突 / 不完整 / 漂移检查（Alpha） | 英文 | 可选 LLM 验证 | 无 Dify / Qdrant | 无 | 无 | 无 | CLI 为主 |
| [ragas](https://github.com/explodinggradients/ragas) | RAG 答案质量评测（faithfulness 等） | 英文为主 | LLM-as-judge（多为云端） | 无知识库连接器 | 不查 | 无 | Web dashboard | 评答案，不体检知识库本体 |
| [deepeval](https://github.com/confident-ai/deepeval) | LLM 应用评测框架（单测式） | 英文为主 | LLM-as-judge / 指标 | 无知识库连接器 | 不查 | 无 | Web / 实验追踪 | pytest 式评测，评答案不评库 |

star 数于 2026-12-22 通过 GitHub API 复核（`explodinggradients/ragas` 已重定向到 `vibrantlabsai/ragas`）：rag-index-audit **0★**、doclint **1★**、ragas **16,665★**、deepeval **20,399★**。

和其他工具的差异：本地 Qwen 判官（语义矛盾 / 过期复核）、Dify / Qdrant 直连、中文文档与切块断裂规则、修复队列、Web 控制台 + 一键 Docker。已吸收 rag-index-audit 的敏感信息检查（中文：手机号 / 身份证 / 银行卡 / 邮箱）、生命周期字段、规则编号与 `disable` / `severity` 覆写、SARIF；doclint 的按内容哈希增量缓存与断链 / 空承诺章节列入后续路线；ragas / deepeval 的通用答案评测、幻觉检测与知识图谱不作为当前版本目标。检索评测、配置对比与（经人工校准的）生成质量评测属于后续路线，详见 [docs/ROADMAP.md](docs/ROADMAP.md)。

## 隐私与安全

- **报告、导出与修复队列会包含知识库原文片段**（包括敏感值的上下文），**请勿公开上传**到公开 Issue、截图或示例仓库；分享前先脱敏或打码。判官缓存（容器内 CLI 为当前目录 `.kblint/cache.json`，Web 端为 `$KBLINT_HOME/cache.json`）的键是 sha256 哈希、值为判官返回的 `verdict` / `reason` / `suggestion`，其中 `reason` 可能引用原文片段，同样不要公开上传，分享前先检查脱敏。
- 敏感信息类规则只在高置信时报告（身份证校验位 / 银行卡 Luhn），报告与导出里的敏感值已脱敏（如 `138****1234`）；但片段上下文仍是原文，仍可能反推出信息。
- 数据全程本地：没有云端 API 调用；判官只连你指定的本地 Ollama；不存向量、不上传知识库。宿主机 `./kb`（以及 `.env`、`./out`）默认已加入 `.gitignore`，避免把私有知识库或 API key 误提交到公开仓库。
- Dify 等 API key 只在请求内存 / 环境变量（`DIFY_API_KEY`）里使用，不写库、不写日志、不进报告。
- Web 控制台在容器内监听 `0.0.0.0:8000`，Docker Compose 端口默认只绑定 `127.0.0.1:8000:8000`，**没有登录鉴权，不要暴露到公网**；改成 `8000:8000` 仅用于局域网演示并自行承担风险。本地目录访问受 `KBLINT_ALLOWED_ROOTS` 白名单与真实路径前缀校验限制，拒绝 `..` 与符号链接逃逸；挂载到容器的知识库目录是只读的。Web API 还会校验 `Host` 白名单（`KBLINT_ALLOWED_HOSTS`，默认 `localhost` / `127.0.0.1` / `::1`）以及写请求的 `Origin` 同源，缓解本地服务被 DNS rebinding 利用。
- Web 控制台的运行数据（报告文件与 SQLite 索引）保存在 `kblint-data` 卷（容器内 `KBLINT_HOME=/home/kblint/.kblint`）；容器内 CLI 的报告写到 `/out`（`--out` / `--json` / `--fix-queue`），判官缓存写到当前目录 `.kblint/cache.json`。共享机器上请留意这些目录的读取权限。

## 常见问题与故障排查
- **端口 8000 被占用 / 页面打不开**：在 `.env` 里设置 `KBLINT_PORT=8080`，再执行 `docker compose up -d --wait`，改为访问 `http://localhost:8080`。仍然打不开时先看 `docker compose ps` 与 `docker compose logs -f kblint`，确认服务 healthy。
- **新建页看不到我的目录，或根目录显示“不可用”**：控制台只能看到 `KBLINT_ALLOWED_ROOTS` 中列出的**容器内**路径（默认 `/data/docs:/demo`）。把宿主机目录挂进 `docker-compose.yml` 的 `volumes`，并让 `KBLINT_ALLOWED_ROOTS` 与容器内挂载点一致（多目录用英文冒号 `:` 分隔），然后 `docker compose up -d` 重建容器；根目录缺失、不是目录或不可读时，新建页和启动日志都会给出原因。
- **体检结果是空的，或 CLI 退出码 1 提示空知识库**：默认 `./kb` 为空，`fail_on_empty` 默认开启会让空库门禁失败。把 `.md` / `.txt` / `chunks.jsonl` 放进 `./kb`（或 `.env` 里改 `KBLINT_DOCS_DIR`），或临时用 `--allow-empty` / 配置 `thresholds.fail_on_empty: false` 放行；先体验可用 `/demo/dirty-kb`。
- **Git Bash（MSYS）下容器内路径被改写**：`--source /data/docs`、`--out /out/...` 等参数前加 `MSYS_NO_PATHCONV=1`，或改用 PowerShell / CMD；`docker compose` 命令本身不受影响。
- **Linux 上写 `/out` 或旧卷报权限错误**：`./out` 需对容器内 UID 1000 可写。先运行 `id -u` 与 `id -g` 取得数字，写入 `.env` 的 `KBLINT_UID` 与 `KBLINT_GID` 后 `docker compose up -d --build --wait`，或临时 `sudo chown -R 1000:1000 out`；从旧镜像升级或改动 UID 后，已有 `kblint-data` 卷可用上文“旧数据卷权限迁移”的 `chown` 命令修复。
- **判官显示不可用 / 连不上 Ollama**：先确认宿主机已执行 `ollama pull qwen3:4b` 且 Ollama 正在运行。复用本机 Ollama 时默认地址是 `http://host.docker.internal:11434`（Linux 上需 `OLLAMA_HOST=0.0.0.0` 重启 Ollama）；纯容器 Ollama 需在 `.env` 设置 `OLLAMA_BASE_URL=http://ollama:11434` 并用 `docker compose --profile ollama up -d --wait` 启动、`docker compose exec ollama ollama pull qwen3:4b` 拉取模型；不确定时用 `--no-judge` 或控制台“无判官”先跑确定性规则。
- **我的历史记录 / 报告 / 拉取的模型丢了**：Web 运行记录与判官缓存在命名卷 `kblint-data`，容器内 Ollama 模型在 `ollama` 卷；`docker compose down -v` 会连同卷一起删除。只想停服务请用 `docker compose down`。CLI 报告写到 `./out`（容器 `/out`），不会随 `down` 删除。
- **想不用本地构建、直接跑发布镜像**：`docker compose pull` 后 `docker compose up -d --no-build --wait`；需要固定版本时在 `.env` 设置 `KBLINT_TAG=0.2.0` 之类的 tag（GHCR 上的版本 tag **不带 `v` 前缀**）。改了本地代码则用 `docker compose up -d --build --wait` 重建。
- **Dify / Qdrant 连接失败**：容器内访问宿主机上的服务时，不能写 `localhost`（那是容器自己），请写 `host.docker.internal` 或局域网地址；`DIFY_API_KEY` 可放 `.env`，也可在控制台表单临时填写；Qdrant 自定义 payload 字段可用 `field_map` 映射。

## 开发与测试

后端：`uv venv && uv pip install -e ".[dev]"`（或 `python -m pip install -e ".[dev]"`）后运行 `pytest -q`、`ruff check src tests eval scripts`；前端：`cd web && npm ci && npm run test && npm run type-check && npm run build`。Docker 一键部署的构建与冒烟测试由 CI 的 `docker` job 执行。

## English

English documentation: [README.en.md](README.en.md)

KB Lint is a local-first quality checker and CI gate for Chinese RAG knowledge bases. It combines 7 categories of deterministic rules with an optional local Ollama judge, and ships a Chinese HTML report, JSON, SARIF, a Markdown fix queue and a Web console. Everything runs through one Docker Compose command (`docker compose up -d --wait`): the Web console is at http://localhost:8000, the CLI is available via `docker compose run --rm kblint ...`, a built-in demo knowledge base is mounted at `/demo/dirty-kb`, and your own documents go into `./kb` (mounted read-only to `/data/docs`). Copy `.env.example` to `.env` to change the port, docs directory or Ollama URL. All processing stays on your machine.

## License

MIT，见 [LICENSE](LICENSE)。
