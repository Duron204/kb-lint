# KB Lint 评测说明

本目录是 KB Lint 的自建评测集与评测脚本。README「实测数据」一节的所有数字都由
`eval/render_metrics.py` 从 `eval/results/*.json` 渲染而来；本文说明数据从哪来、指标怎么算、
怎么复现以及这套评测的局限。

**先说清楚**：所有数据都是本项目自建的合成集（`eval/goldset`、`eval/pairs`），不是第三方基准，
也不代表真实企业知识库的脏数据分布。

## 数据集构成

基准日固定为 **2026-12-22**（`eval/goldset_lib.py` 中的 `EVAL_TODAY`）。所有合成数据完全确定性
生成（不使用随机数与时间戳），重跑与已提交结果逐字节一致；身份号、银行卡号等敏感值由生成器按
校验算法构造（格式合法），仅用于触发规则，不对应任何真实个人。

### 三套合成知识库（`eval/goldset/`）

| 数据集 | 内容 | 缺陷（文档级 / 块级） | 用途 |
| --- | --- | ---: | --- |
| `clean` | 12 篇健康中文文档（人事 / 财务 / 客服三个业务域） | 0 | 验证确定性规则不误报（缺陷集为空时 recall 记 1.0，issue 为 0 时 precision 记 1.0） |
| `dirty` | 74 篇文档 + `chunks.jsonl`（14 篇文档 / 15 行块）+ `splitter_docs/` 3 篇 | 文档级 92 + chunks.jsonl 块级 12 + 切块器 3 = 107 | 7 类缺陷全覆盖，每类 ≥ 10 个缺陷 |
| `mixed` | 5 篇正常文档 + 9 篇含缺陷文档（共 14 篇，11 个缺陷；10 条 issue，其中 1 条 conflict issue 覆盖两篇文档的 2 个缺陷） | 11（10 条 issue 恰好命中） | 更接近真实库的稀疏混合分布 |

`dirty` 按类的缺陷数：`duplicate` 14、`stale` 12、`noise` 36、`metadata` 10、`sensitive` 10、
`conflict` 10（以上为文档级缺陷），`chunking` 12（`chunks.jsonl` 块级）+ 3（类 Dify 切块器）。

**缺陷注入方式**（全部写在 `eval/goldset_lib.py`，可读可审）：

- `duplicate`：完全相同的文档对、仅改一个非数字词的近重复文档对、整篇正文重复的文档对；
- `stale`：frontmatter 的 `date` 超龄（默认 365 天）、同族多版本并存（`version`）、`expires` /
  `valid_until` 已过期、`superseded_by` 非空、`status: draft`、`review_by` 逾期、`effective` 未到；
- `metadata`：缺少 `source` / `date` / `title`（评测配置额外要求 `required_metadata: ["date"]`）；
- `sensitive`：校验位合法的 18 位身份证号、Luhn 通过的 16–19 位银行卡号、手机号（1390000 号段）、
  `example.com` 邮箱；
- `conflict`：10 组同模板、数值不同的政策句对（住宿标准、违约金比例、年假天数等），确定性模式下
  以“待复核”候选出现；
- `noise`：U+FFFD / 私用区乱码字符、UTF-8 被误解码的 mojibake 片段、跨文档重复样板行、全半角标点混用；
- `chunking`：`chunks.jsonl` 中直接注入断表（KB-CHK-001）、孤立标题（KB-CHK-002）、过短 / 过长
  （KB-CHK-003）、截断（KB-CHK-004）；`splitter_docs/` 的 3 篇文档交给内置“类 Dify”切块器
  `split_dify_like` 实际切块，验证切块器输出上的断表 / 孤立标题 / 截断，避免“自己造缺陷再测自己”。

真值（ground truth）在 `eval/goldset/<name>/defects.json`：`defects` 为文档级 / 块级缺陷，
`splitter_defects` 为类 Dify 切块器输出的缺陷；`dirty / 文档` 运行只评 6 个非 chunking 类，
`chunks` 与 `splitter` 运行只评 `chunking`，`clean / 文档` 评全部 7 类。

### 120 对标注候选对（`eval/pairs/labeled.jsonl`）

| kind | label | 对数 | 含义 |
| --- | --- | ---: | --- |
| `conflict` | `conflict` | 30 | 数值 / 日期 / 规定互相矛盾 |
| `conflict` | `consistent` | 30 | 同义改写或可同时成立，不矛盾 |
| `paraphrase` | `conflict` | 30 | 同一信息的换种说法（属于冗余重复） |
| `paraphrase` | `consistent` | 30 | 互补信息，都应保留 |

正类为 `label == "conflict"`（共 60 对）。候选对由作者按模板人工编写，文案为合成数据。

### 规模集（1000 块）

`eval/goldset_lib.py` 的 `build_scale_documents(200, 5)` 生成 200 篇文档 × 每篇 5 块 = 1000 块，
前 10 篇按对嵌入矛盾句，另有少量重复段落、过期文档与合成手机号，其余为健康填充文本。
规模评测用于测耗时、judge 调用次数与（带判官时）显存，不对这份数据计 precision / recall。

## 评测口径

### 确定性规则（`eval/run_rules_eval.py`）

- issue 要与缺陷匹配，**类别必须相同**（`issue.category == defect.category`）；
- 块级缺陷（`chunk_id` 非空）要求 issue 的 `chunk_ids` 命中该块；
- 文档级缺陷要求 `issue.document_id == defect.document_id`，或 issue 的任一 `chunk_id` 形如
  `<document_id>#<序号>`；
- `tp` = 命中 ≥ 1 个缺陷的 issue 数，`matched` = 被 ≥ 1 个 issue 命中的缺陷数；
- `precision = tp / issues`，`recall = matched / defects`；**分母为 0 时记 1.0**
  （issues 为 0 视作没有误报，defects 为 0 视作没有漏报；`clean / 文档` 的 0 issue / 0 缺陷即按此约定记
  1.000 / 1.000）；
- 浮点统一 `round(x, 4)`；结果 JSON 不含时间戳，保证可重复。

### 判官（`eval/run_judge_eval.py`）

- 逐对比较 `verdict` 与 `label`：`accuracy = (verdict == label) 的对数 / 总对数`；
- **正类为 `label == "conflict"`**：`precision = TP / 预测为 conflict 的对数`，
  `recall = TP / 标注为 conflict 的对数`；分母为 0 时记 **0.0**（与规则评测不同：判官没有预测出任何
  正类时精度按 0.0 处理）；
- verdict 为 `unclear` 或调用失败（`None`）**一律计入错误**（会同时拉低 accuracy，并计进
  `unclear` / `failed` 列）；
- 每个模型使用全新临时目录下的判官缓存，保证真实调用模型、不吃缓存；逐个模型先 `check_ready()`，
  模型不可用时脚本以退出码 2 结束、不写结果文件；
- 除顶层指标外，还按 `kind`（`conflict` / `paraphrase`）分组给出同口径的 `by_kind`。

### 规模（`eval/run_scale_eval.py`）

- 无判官与带判官两段都用 `time.perf_counter()` 实测 `run_check` 耗时（秒，保留 2 位小数）；
- 带判官时的峰值显存由后台线程每 0.2 秒调用一次 `nvidia-smi --query-gpu=memory.used` 采样取最大值
  （`peak_vram_mib`），无采样或采样全失败时为 `null`（README 渲染为 `—`，不写 0）；
- `judge_calls` 来自 `report.judge_meta.pairs_judged`，另有 `judge_failed` / `judge_unreviewed`；
- 判官不可用时退出码 2，不覆盖已有结果文件。

## 复现命令

在仓库根目录、已安装依赖（`uv pip install -e ".[dev]"`）的环境中运行：

```bash
# 1) 确定性规则评测（无需 Ollama / 网络）→ eval/results/rules.json
python eval/run_rules_eval.py

# 2) 判官评测（需要本地 Ollama，且已 ollama pull qwen3:4b）→ eval/results/judge.json
python eval/run_judge_eval.py --models qwen3:4b
#    要同时跑 8b：先 ollama pull qwen3:8b，再 python eval/run_judge_eval.py --models qwen3:4b,qwen3:8b
#    （脚本默认 --models qwen3:4b,qwen3:8b，未拉取 8b 时会在 4b 跑完后以退出码 2 结束）
#    当前提交的结果由本机已有的 qwen2.5-coder:7b 跑出：
python eval/run_judge_eval.py --models qwen2.5-coder:7b

# 3) 规模评测：无判官（默认）→ eval/results/scale.json
python eval/run_scale_eval.py
#    带判官（需要本地 Ollama；采样显存需要 nvidia-smi）
python eval/run_scale_eval.py --judge-model qwen3:4b
```

三个脚本都支持 `--out` 指定输出路径；`run_judge_eval.py` 还支持 `--models`、`--base-url`，
`run_scale_eval.py` 支持 `--judge-model`、`--base-url`，`run_rules_eval.py` 支持 `--goldset`。
`eval/generate_goldset.py` 可按 `goldset_lib` 重新生成 gold set / 候选对文件（结果应与提交的文件一致）。

## 把结果写入 / 校验 README

`eval/render_metrics.py` 把 `eval/results/` 下的 JSON 渲染成 README「实测数据」一节的固定区块
（`rules.json` 必需；`judge.json`、`scale.json` 可缺，缺失时渲染为“尚未在本机完成”并给出复现命令）：

```bash
# 更新 README 中 <!-- metrics:start --> 与 <!-- metrics:end --> 之间的内容（不要手改区间内容）
python eval/render_metrics.py --update README.md

# 校验 README 的指标区块是否与当前结果一致（一致打印 metrics up to date 并退出 0，不一致打印 unified diff 并退出 1）
python eval/render_metrics.py --check README.md
```

- `--results DIR` 指定结果目录，默认 `<仓库根>/eval/results`，相对路径按仓库根解析（不依赖 cwd）；
- `--quiet` 不打印成功提示；
- 标记缺失时脚本报错并以退出码 1 结束。

## 当前实测状态

- **确定性规则**：已完成，结果见 `eval/results/rules.json`（`dirty / 文档` 92/92、`chunks.jsonl`
  12/12、类 Dify 切块器 3/3、`mixed / 文档` 10 issues / 11 defects、`clean / 文档` 0/0，各运行与
  各分类 precision / recall 均为 1.000）。
- **规模（无判官）**：已完成，结果见 `eval/results/scale.json` 的 `no_judge`（200 篇文档 / 1000 块，
  耗时约 2.0 秒，健康分 86，已确认 9，待复核 5，issues 14）。
- **判官评测**：已在本机用 `qwen2.5-coder:7b` 完成，结果见 `eval/results/judge.json`
  （120 对，accuracy 0.400、precision 0.821、recall 0.533、unclear 37、failed 0，耗时 430.61s；
  其中 `conflict` 子集 accuracy 0.767 / recall 1.000，`paraphrase` 子集 accuracy 0.033 / unclear 29）。
  本机未安装默认的 `qwen3:4b` / `qwen3:8b`，因此这份结果**不代表默认模型的表现**；代码模型在同义
  重复判定上大量返回 `unclear`，如需默认模型数据请先 `ollama pull qwen3:4b` 再执行
  `python eval/run_judge_eval.py --models qwen3:4b`（要跑 8b 需先 `ollama pull qwen3:8b`，再用
  `--models qwen3:4b,qwen3:8b`）。
- **规模（带判官）**：**尚未在本机完成**——`eval/results/scale.json` 的 `judge` 为 `null`；复现命令：
  `python eval/run_scale_eval.py --judge-model qwen2.5-coder:7b`（或已拉取的对话型模型）。

评测完成后重新运行上面的 `run_*_eval.py` 与 `python eval/render_metrics.py --update README.md` 即可把
真实数字写进 README（渲染器会自动切换为表格，不需要手改数字）。

## 局限

- **合成集，非第三方基准**：三套知识库与 120 对候选对都是作者按模板构造的中文合成数据，缺陷数量、
  模板句式与分布都远比真实库规整；在真实知识库上的 precision / recall 可能明显低于这里的 1.000。
- **作者单人标注**：候选对的 `label` 与缺陷 ground truth 由作者单人编写，没有双人标注与仲裁，也没有
  人工复核的置信度；判官评测的 accuracy 依赖这套标注口径。
- **规则阈值在合成集上调过**：`eval/goldset_lib.py` 的 `EVAL_CONFIG` 与默认规则参数是按合成集特征
  选的，换到真实知识库可能偏松或偏严。
- **未覆盖真实脏数据分布**：没有真实 Dify / Qdrant 导出的知识库样本，也没有 PDF / Word 转换遗留的
  真实乱码；规模集同样是合成文档，耗时不代表所有硬件与所有规则组合。
- **判官评测覆盖面有限**：已测本地 Ollama 的 `qwen2.5-coder:7b`（因本机没有 `qwen3:4b` / `qwen3:8b`），
  结果显示代码模型在 `paraphrase` 同义重复子集上大量输出 `unclear`，总体 accuracy 只有 0.400；这不代表
  对话型模型（如 `qwen3:4b`）的表现，需拉取后重跑。候选对是模板化短句，未覆盖长段落、多语言混杂、
  对抗性输入；模型答案有随机性（虽然 `temperature=0`）。
- **规模评测是单机测量**：耗时取决于 CPU / 磁盘 / Python 版本；显存采样依赖 `nvidia-smi`，在无
  NVIDIA GPU 的机器上峰值显存会渲染为 `—`。
