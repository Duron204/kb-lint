# KB Lint 路线图

当前基线：**v0.2.0**（Docker-only 一键部署）。  
定位：本地优先的中文 RAG 知识库质量体检与评测工具——先查知识库干不干净，再验证检索准不准、回答有没有根据，最后用可复现实验判断改动是否有效。

保持以下底线不变：

- 默认一条命令 `docker compose up -d --wait` 启动，端口只绑定 `127.0.0.1`；
- 默认只使用 SQLite 与本地 Ollama，不把 PostgreSQL / Redis / Nginx / LangGraph 作为默认依赖；
- 数据不出本机；知识库只读挂载，不自动修改知识库；
- 每条结论可追溯到证据、配置快照与版本号；已实现、计划与非目标分开写。

## Now（已完成，持续维护）

- Docker-only 交付：GHCR 多架构镜像、非 root 用户、健康检查、可选 Ollama profile、`.env.example`；
- 7 类 25 条规则编号（重复 / 过期 / 切块断裂 / 编码噪声 / 缺失元数据 / 敏感信息 / 矛盾候选）；
- 可选本地 Ollama 判官复核矛盾、同义重复与多版本建议，带缓存、prompt 版本与失败语义；
- 健康分、门禁（`fail_on` / `fail_under` / `fail_on_unverified` / `fail_on_empty`）、HTML / JSON / SARIF / Markdown 修复队列；
- Web 控制台：新建体检、运行进度与报告、历史趋势、导出；Host/Origin 校验；判官旧版本文本与报告字段脱敏；
- 自建合成评测集（rules / judge / scale），README 数字由 `eval/render_metrics.py` 渲染校验；
- 判官真实评测证据（`eval/results/judge.json`，使用本机已拉取的模型，局限如实标注）。

## Next（下一阶段，尚未实现）

### 阶段 1：检索评测 MVP（优先）

- QA 评测集 JSONL 契约：`question_id / question / reference_answer / relevant_document_ids / relevant_chunk_ids / category / no_answer`，加载时校验文档与块 ID；
- 手写 30–50 道演示题（覆盖事实、流程、多文档、多条件，含约 10% 无答案题）；
- 本地快照检索：复用现有连接器取块，调用本地 Ollama `/api/embed`，进程内余弦相似度 Top-K（不依赖向量库服务）；也支持导入外部检索 trace JSONL；
- 指标：文档级 Precision@K / Recall@K / Hit Rate@K / MRR，同文档多块去重，无答案题单独统计，输出逐题 top-k 证据；
- 入口：CLI `kblint eval-retrieval`、FastAPI 接口、Web 检索评测页、HTML/JSON 报告；SQLite 增加 `evaluations` 表。

### 阶段 2：配置对比与切分实验

- 复用 `split_dify_like`，对 `chunk_size` / `chunk_overlap` / Top-K 做控制变量实验；
- 把检索指标与切块/重复体检结果并排展示，量化“召回提升 vs 断表变多”的取舍；
- SQLite `experiments` 表保存完整配置快照、知识库指纹、逐题结果；CLI/Web 对比报告；
- 第二阶段再评估可选 BM25 / hybrid，不引入重型检索依赖。

### 阶段 3：生成质量评测（先校准、后功能）

- 先实现 1–2 个可校准指标（建议 Faithfulness + 引用支撑的确定性检查），复用现有 Ollama 判官客户端与缓存；
- 保存原始模型输出、证据 span、模型名 / prompt 版本 / 温度；失败与 `unclear` 单独计数；
- 做 20–30 条人工抽查，报告一致率与分歧案例；未达到一致率门槛的指标不上线；
- 云端 LLM 必须显式 opt-in，默认只用本地 Ollama。

### 阶段 4：证据化诊断与数据集辅助生成（可选）

- 先做确定性诊断规则引擎：每条假设绑定指标值、题号、issue ID 和建议验证实验；人工采纳后回填实验结果；
- LangGraph 仅作为最后的可选薄层封装已有只读工具，LLM 不计算指标、不编造引用；
- QA 辅助生成只做 CLI 草稿 + 人工审核，记录生成模型与审核状态，不与评审使用同一模型形成自证循环。

## Later（明确后置 / 非目标）

- PDF / DOCX 上传解析、OCR、清洗与自建 Embedding / 向量入库流水线（交给上游 RAG，KB Lint 作为 evaluator 读取）；
- 多用户注册、JWT / RBAC、项目级隔离、PostgreSQL、Redis、Nginx、独立任务执行器；
- LangChain 整条依赖、LangGraph 六工具 HITL Agent、自动采信 LLM 生成的评测题；
- 统一 `{code, message, data}` 返回包装（保留现有 REST + 真实 HTTP 状态码）；
- 通用答案评测/幻觉检测与知识图谱的全量实现（仅保留经校准的少量生成指标）。

## 原则

1. **先评测、后功能**：每个新指标先写口径、校准集与验收标准，再写 UI；
2. **证据优先**：保留原始输出、配置快照、输入指纹与版本号，报告给出样本量与逐题明细；
3. **保持一键 Docker**：每个阶段独立可演示、可回滚，不破坏现有 30 秒体验；
4. **诚实标注**：已实现、计划、非目标分开写；未验证的能力不写进 README 与简历。
