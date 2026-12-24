# 发布帖草稿

> 使用说明：以下四段可直接取用或按平台微调。所有版本都遵守两条口径：
> 1. **实测数据来自自建合成集，非第三方基准**；判官（本地 Ollama）准确率实测尚未在本机完成，**不写任何判官准确率数字**。
> 2. **报告、导出与修复队列含知识库原文片段，请勿公开上传**（包括判官缓存 `.kblint/cache.json`）。
>
> 发布前把链接替换为实际仓库地址 `https://github.com/Duron204/kb-lint` 与 GHCR 镜像 `ghcr.io/duron204/kb-lint:0.1.1`。

---

## 1. 掘金 / 公众号长文

**标题**：《我把 RAG 知识库体检做成了一个开源工具》

**摘要（约 250 字，可直接放平台摘要栏）**：

> RAG 效果差，很多时候不是模型的问题，而是知识库里早就堆满了重复块、过期文档、被切断的表格和互相矛盾的数字。我做了 kb-lint：本地优先的 RAG 知识库质量体检 + CI 门禁，7 类确定性规则 + 可选本地 Ollama 判官，直连 Dify / Qdrant，输出中文 HTML 报告、JSON、修复队列和 SARIF。一条 `docker compose up -d` 就能在浏览器里看报告。本文讲为什么做、它和 ragas / deepeval / rag-index-audit 有什么区别、实测数据与局限。

**正文大纲**：

1. **为什么做**（约 400 字）
   - 常见 RAG 排查只盯答案和检索，知识库本体没人查：重复块、过期政策、断掉的 Markdown 表格、乱码、缺失元数据、敏感信息、金额 / 日期矛盾。
   - 中文知识库的坑：Dify 类切块器会把表格和标题拦腰截断，通用英文工具不查这些。
   - 现有办法要么靠人肉抽查，要么写一次性脚本，没有可复用的门禁。
   - 目标用户：用 Dify / RAGFlow / Qdrant / 本地文件做知识库的个人和团队；核心诉求是只读、本地、零 API 费、中文报告、能进 CI。

2. **它是什么 / 30 秒体验**（约 300 字）
   - 一句话定位：本地优先的 RAG 知识库质量体检 + CI 门禁。
   - 7 类检查：重复、过期、切块断裂、编码噪声、缺失元数据、敏感信息、矛盾候选（确定性规则打底，本地 Qwen 判官只复核候选对）。
   - 输出物：0–100 健康分、中文 HTML 报告、JSON、Markdown 修复队列、可选 SARIF、退出码门禁、GitHub Action。
   - 两种上手方式：`docker compose up -d`（打开 `http://localhost:8000` 用 Web 控制台）或从 Release 安装 wheel（`python -m pip install https://github.com/Duron204/kb-lint/releases/download/v0.1.1/kblint-0.1.1-py3-none-any.whl`）后 `kblint serve`（PyPI 发布后也可 `pipx install kblint`）。
   - **截图位置**（发布时上传并替换为图床或本地图片）：
     - 首屏 / 新建体检：`docs/images/console-new-run.png`
     - 体检报告与问题详情：`docs/images/console-run-detail.png`
     - 历史记录与分数趋势：`docs/images/console-history.png`

3. **和 ragas / deepeval / rag-index-audit 的区别**（约 400 字，可放一张对照表）
   - **ragas / deepeval**：评测 RAG 的**答案质量**（faithfulness、相关性等），LLM-as-judge，多为英文 / 云端；不体检知识库本体，也不直连 Dify / Qdrant。
   - **rag-index-audit**：定位接近（索引体检 + 评分 + CI 门禁 + SARIF），但英文、无判官、不查切块断裂、无修复队列、无 Web / Docker，也不直连 Dify / Qdrant。
   - **kb-lint 的差异点**：本地 Qwen 判官复核语义矛盾 / 同义重复 / 多版本（不是全量让 LLM 看，只复核规则筛出的候选）；Dify / Qdrant 直连，不用先导 JSONL；中文文档与切块断裂规则（断表、孤立标题、截断、过短过长）；可执行修复队列（`re-ingest` / `re-chunk` / `delete` / `review`）；Web 控制台 + 一键 Docker Compose；GitHub Action + SARIF + 退出码门禁。
   - 诚实说明局限：v0.1 不做答案评测、幻觉检测、知识图谱；Web 控制台无登录鉴权，默认只监听 `127.0.0.1`（Docker Compose 默认端口也只绑定本机），不要暴露公网。

4. **实测数据（引用 README，照抄不改数字）**（约 350 字）
   - 数据来自**自建合成集 `eval/goldset`，非第三方基准**（`clean` / `dirty` / `mixed` 三套合成中文知识库 + 120 对作者标注候选对），评测方法、指标口径与局限见 `eval/README.md`。
   - 确定性规则（对照注入的 `defects.json`）：
     - dirty / 文档：92 issues / 92 defects，precision 1.000，recall 1.000；
     - dirty / `chunks.jsonl`：12 / 12，precision 1.000，recall 1.000；
     - dirty / 类 Dify 切块器：3 / 3，precision 1.000，recall 1.000；
     - mixed / 文档：10 issues / 11 defects（一条 conflict issue 覆盖两个缺陷，口径见 eval/README.md），precision 1.000，recall 1.000；
     - clean / 文档：0 issues / 0 defects，precision 1.000（无误报）。
   - 规模（200 篇文档 / 1000 块，基准日 2026-12-22）：未启用判官 1.7 秒，健康分 94，已确认 9，待复核 5。
   - **判官实测尚未在本机完成**：还没用本地 Ollama 在标注候选对上跑完评测，因此本文不展示判官准确率数字；复现命令是 `python eval/run_judge_eval.py --models qwen3:4b`，带判官规模评测是 `python eval/run_scale_eval.py --judge-model qwen3:4b`。
   - 强调：合成集上的 1.000 不代表真实库零误报，欢迎用误报模板反馈真实误报 / 漏报案例。

5. **最快的体验方式**（约 200 字）
   ```bash
   cp -r examples/dirty-kb ./docs/dirty-kb   # 换成你自己的知识库就放到 ./docs/ 下
   docker compose up -d
   # 打开 http://localhost:8000 → 新建体检 → 根目录选 /data/docs → 相对路径填 dirty-kb → 开始体检
   ```
   - `docker-compose.yml` 把宿主机 `./docs` 只读挂载到容器内 `/data/docs`（`KBLINT_ALLOWED_ROOTS=/data/docs`），所以 Web 控制台只能看到这个目录；端口默认只绑定本机 `127.0.0.1:8000:8000`。
   - 判官可选：复用本机 Ollama（`ollama pull qwen3:4b`；Windows / macOS 的 Docker Desktop 通常可直接连上本机 Ollama，连不上时常见于 Linux，再设 `OLLAMA_HOST=0.0.0.0` 重启 Ollama 重试），或 `OLLAMA_BASE_URL=http://ollama:11434 docker compose --profile ollama up -d` 纯容器；不接判官也能跑确定性模式。
   - 直接连 Dify：`kblint check --source dify --base-url http://localhost/v1 --dataset-id <dataset_id>`（API key 放 `DIFY_API_KEY`）；连 Qdrant：`kblint check --source qdrant --url http://localhost:6333 --collection docs`。
   - CI 门禁：`kblint check --source ./docs --fail-under 80 --fail-on critical --sarif kblint.sarif`，或直接用 GitHub Action `Duron204/kb-lint@v0.1.1`。

6. **隐私与安全提醒（正文醒目位置保留）**（约 150 字）
   - **报告、导出与修复队列会包含知识库原文片段，请勿公开上传**到公开 Issue、截图或示例仓库；分享前先脱敏或打码。判官缓存 `.kblint/cache.json` 同样含候选片段文本。
   - 敏感信息规则只在高置信时报告，报告与导出里的敏感值已脱敏（如 `138****1234`），但片段上下文仍可能反推出信息。
   - 全程本地：无云端 API 调用；判官只连你指定的本地 Ollama；不存向量、不上传知识库。
   - Web 控制台默认只监听 `127.0.0.1`（Docker Compose 默认端口也只绑定本机），v0.1 没有登录鉴权，不要暴露公网。

7. **致谢与求反馈**（约 150 字）
   - 欢迎 star、提 issue、用误报 / 漏报模板反馈（请附脱敏片段）；欢迎提供可公开的脱敏真实知识库样本。
   - 后续计划：v0.2 考虑检索日志、语义候选召回（Ollama embedding）、PDF/DOCX 解析等；v0.1 先把规则、报告和上手体验打磨稳。
   - 仓库：`https://github.com/Duron204/kb-lint`；安装：`python -m pip install https://github.com/Duron204/kb-lint/releases/download/v0.1.1/kblint-0.1.1-py3-none-any.whl`（PyPI 发布后可 `pipx install kblint`）；镜像：`ghcr.io/duron204/kb-lint`。

---

## 2. V2EX 分享帖

**节点建议**：分享创造 / 程序员

**标题**：开源了一个本地优先的 RAG 知识库体检工具：7 类规则 + 本地 Qwen 判官，一条 docker compose up -d 看中文报告

**正文**：

大家好，分享一个我做的开源小工具 **kb-lint**：给 RAG 知识库做“体检”的命令行 + Web 控制台，MIT 协议。

**动机**：折腾 RAG 时发现，答案不准、召回差，很多时候是知识库本体脏了——重复块、过期文档、被切块器拦腰砍断的表格和标题、乱码、缺元数据、敏感信息、金额 / 日期互相矛盾。这些用向量检索和答案评测都看不出来，只能人肉翻原文。所以做了个只读体检工具：扫知识库本体，给 0–100 健康分和可执行的修复队列。

**能做什么**：
- 7 类检查：重复、过期、切块断裂（断表 / 孤立标题 / 截断）、编码噪声、缺失元数据、敏感信息（身份证 / 银行卡 / 手机号 / 邮箱）、矛盾候选；
- 可选本地 Ollama 判官（默认 `qwen3:4b`，可切 `qwen3:8b`），只复核确定性规则筛出的候选对（矛盾 / 同义重复 / 多版本），不是全量丢给 LLM，也不需要云端 API；
- 来源支持本地目录 / `chunks.jsonl`、**Dify 知识库直连**、**Qdrant 集合直连**；
- 输出中文 HTML 报告、JSON、Markdown 修复队列、可选 SARIF；支持 `--fail-under` / `--fail-on` 退出码门禁和 GitHub Action；
- Web 控制台 + Docker Compose：一条命令起服务，浏览器里选目录、跑体检、看趋势。

**一键体验**：

```bash
cp -r examples/dirty-kb ./docs/dirty-kb   # 换成你自己的知识库就放到 ./docs/ 下
docker compose up -d
# 打开 http://localhost:8000 → 新建体检 → 根目录选 /data/docs → 相对路径填 dirty-kb → 开始体检
```

不想用 Docker 也可以从 Release 安装 wheel 后 `kblint serve`（`python -m pip install https://github.com/Duron204/kb-lint/releases/download/v0.1.1/kblint-0.1.1-py3-none-any.whl`；PyPI 发布后可用 `pipx install kblint`）。判官要接本机 Ollama 的话，先 `ollama pull qwen3:4b`（Windows / macOS 的 Docker Desktop 通常可直接连上本机 Ollama；连不上时常见于 Linux，再把 `OLLAMA_HOST` 设为 `0.0.0.0` 后重启 Ollama）；不接判官也能跑确定性模式。

**实测数据（说清楚口径）**：仓库 README 里的数字来自**自建合成集**（`eval/goldset`：clean / dirty / mixed 三套合成中文知识库 + 120 对标注候选对），**非第三方基准**：确定性规则在 dirty 文档上 92/92、precision / recall 均 1.000，clean 文档 0 误报；200 篇 / 1000 块无判官耗时 1.7 秒。判官（本地 Ollama）准确率实测尚未在本机完成，所以目前不写判官准确率数字，评测脚本在 `eval/` 里可以自己复现。合成集上的成绩不代表真实库零误报，真实效果还得靠大家的库来检验。

**隐私提醒**：报告、导出和修复队列会包含知识库原文片段，**请勿公开上传**到公开帖 / issue / 截图里；分享前先脱敏，或只截规则统计和健康分。判官缓存 `.kblint/cache.json` 同样含候选片段文本。全程本地运行，无云端 API 调用；Web 控制台默认只监听 `127.0.0.1`（Docker Compose 默认端口也只绑定本机），v0.1 没有登录鉴权，别暴露公网。

**和同类工具的区别**：ragas / deepeval 评的是 RAG **答案质量**，不体检知识库本体；rag-index-audit 定位接近但偏英文、无判官、不查切块断裂、无修复队列和 Web / Docker，也不直连 Dify / Qdrant。kb-lint 主打中文文档 + 中文报告、本地 Qwen 判官、Dify / Qdrant 直连、修复队列、Web 控制台 + 一键 Docker，以及 CI 门禁。

**求反馈**：
- 如果你手上有 Dify / RAGFlow / Qdrant 知识库，欢迎 `docker compose up -d` 试跑一下，告诉我：装没装上、报告看不看得懂、误报多不多、最想修哪类问题；
- 有误报 / 漏报请用仓库的误报模板开 issue（记得先脱敏）；也欢迎提供可公开脱敏的真实知识库 / `chunks.jsonl` 样本；
- 仓库地址：`https://github.com/Duron204/kb-lint`（MIT，欢迎 star / PR）。

---

## 3. Dify / RAGFlow 社区与 AI 交流群短帖（100 字内）

> 合规分享，不刷屏；优先在有明确“分享 / 工具”话题的频道发，附仓库链接。

**短帖正文（98 字）**：

> kb-lint：RAG 知识库体检，直连 Dify，本地 Qwen 判官，docker compose up -d 一键跑。自建合成集实测、非第三方基准；报告含原文请勿公开上传。求真实库样本与反馈

**配套说明（发帖时可作第一条回复，不计入正文）**：
- 仓库：`https://github.com/Duron204/kb-lint`（MIT）；另支持 Qdrant 集合直连与本地目录 / `chunks.jsonl`。
- 入口：`docker compose up -d` → 打开 `http://localhost:8000`，或 Dify 直连 `kblint check --source dify --base-url ... --dataset-id ...`（API key 用 `DIFY_API_KEY`）。
- 判官可选：本地 Ollama `qwen3:4b`，不接也能跑确定性模式；全程本地，无云端调用。
- 隐私：报告 / 修复队列 / 判官缓存含原文片段，请勿公开上传；分享前先脱敏。
- 欢迎用误报模板提 issue，或私信提供可公开的脱敏 Dify 导出 / `chunks.jsonl` 样本。

---

## 4. 英文 HN / Reddit r/Rag 短帖

> 说明：英文 README 已在仓库底部提供（几行概述），可选发 HN “Show HN” 或 Reddit r/Rag；按社区规则只发一次，不刷屏。

**Title**: Show HN: kb-lint – local-first health checks for RAG knowledge bases (Chinese docs, Ollama judge)

**Body** (5–8 lines):

1. I built kb-lint, a local-first quality checker and CI gate for RAG knowledge bases: 7 categories of deterministic rules (duplicates, stale docs, broken chunks/tables, encoding noise, missing metadata, PII, numeric/date conflicts) plus an optional local Ollama judge (qwen3:4b / qwen3:8b) that only reviews candidate pairs.
2. It connects to local folders / chunks.jsonl, Dify datasets and Qdrant collections, and outputs a 0–100 health score, Chinese HTML report, JSON, Markdown fix queue and optional SARIF.
3. One-command demo: `cp -r examples/dirty-kb ./docs/dirty-kb && docker compose up -d`, then open `http://localhost:8000` (pick root `/data/docs`, relative path `dirty-kb`); or install the release wheel (https://github.com/Duron204/kb-lint/releases/download/v0.1.1/kblint-0.1.1-py3-none-any.whl) and run `kblint serve` (`pipx install kblint` once PyPI is live). Everything runs locally with no cloud API calls.
4. Metrics are measured on a self-built synthetic gold set, not a third-party benchmark: deterministic rules hit 92/92 injected defects at precision/recall 1.000 on the dirty set (0 false positives on clean), and a 200-doc / 1000-chunk run takes 1.7s without the judge. The judge accuracy eval has not been run on my machine yet, so no judge accuracy numbers are claimed; scripts are in `eval/`.
5. Privacy: reports, fix queues and the judge cache contain raw source snippets — do not upload them publicly; redact before sharing. The web console binds to 127.0.0.1 and Docker Compose publishes on loopback only; there is no auth in v0.1.
6. Unlike ragas / deepeval (answer-quality evaluation) and rag-index-audit (English, deterministic-only index audit), kb-lint focuses on Chinese docs, Dify/Qdrant connectors, chunk-boundary checks, a fix queue and a web console + Docker setup.
7. Repo: https://github.com/Duron204/kb-lint (MIT). Feedback on install, report readability, false positives and real (redacted) knowledge-base samples is very welcome.
