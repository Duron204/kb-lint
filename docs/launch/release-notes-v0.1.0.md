# KB Lint v0.1.0

> 本地优先的 RAG 知识库质量体检 + CI 门禁。在知识库上线或迭代前扫一遍知识库本体，找出重复、过期、被切断的表格与标题、编码噪声、缺失元数据、敏感信息泄露和数字 / 日期矛盾，给出 0–100 健康分与可执行的修复动作。

## 亮点

- **7 类检查、25 条规则编号**：重复（精确 / 近重复 / 整篇重复 / 判官确认同义重复）、过期（超龄、多版本、失效、草稿 / 撤回、复核逾期）、切块断裂（断表、孤立标题、过短 / 过长、截断）、编码噪声（乱码、mojibake、重复样板行、全半角标点混用）、缺失元数据、敏感信息（身份证 / 银行卡 / 手机号 / 邮箱，报告内已脱敏）、矛盾候选。
- **可选本地 Ollama 判官**：只复核确定性规则筛出的候选对（矛盾 / 同义重复 / 多版本），默认 `qwen3:4b`，可切 `qwen3:8b`；结果按模型与文本哈希缓存，重复运行秒出；不用云端 API。
- **三种连接器**：本地目录 / `chunks.jsonl`、Dify 知识库直连、Qdrant 集合直连。
- **多种输出**：中文单文件 HTML 报告、JSON、Markdown 修复队列（`re-ingest` / `re-chunk` / `delete` / `review`）、SARIF 2.1.0。
- **CI 门禁**：`--fail-under` / `--fail-on` / `--fail-on-unverified` 退出码门禁，附带 GitHub Action（composite）。
- **Web 控制台 + 一键 Docker**：Vue3 界面查看报告、问题筛选、修复队列与健康分趋势；`docker compose up -d` 即可启动，默认只绑定本机 `127.0.0.1:8000`。

## 30 秒体验

```bash
cp -r examples/dirty-kb ./docs/dirty-kb
docker compose up -d
# 打开 http://localhost:8000 → 新建体检 → 根目录选 /data/docs → 相对路径填 dirty-kb → 开始体检
```

也可以不用 Docker：

```bash
pipx install kblint        # PyPI 发布后可用；或直接安装 release 附件里的 wheel
kblint check --source ./docs --fail-under 80 --fail-on critical --sarif kblint.sarif
kblint serve               # 打开 http://127.0.0.1:8000
```

## 实测数据（自建合成集，非第三方基准）

确定性规则在 `eval/goldset` 合成中文知识库上的结果（precision / recall 均为 1.000）：

| 运行 | Issues | Defects |
| --- | ---: | ---: |
| dirty / 文档 | 92 | 92 |
| dirty / `chunks.jsonl` | 12 | 12 |
| dirty / 类 Dify 切块器 | 3 | 3 |
| mixed / 文档 | 10 | 11 |
| clean / 文档 | 0 | 0 |

规模（200 篇文档 / 1000 块，基准日 2026-12-22）：未启用判官耗时 1.7 秒，健康分 94，已确认 9，待复核 5。判官（本地 Ollama）准确率评测尚未完成，因此不展示判官准确率数字；复现脚本在 `eval/`。以上为自建合成集，不代表真实知识库零误报，欢迎用误报模板反馈真实案例（请先脱敏）。

## 截图

![新建体检](https://raw.githubusercontent.com/Duron204/kb-lint/main/docs/images/console-new-run.png)

![体检报告与问题详情](https://raw.githubusercontent.com/Duron204/kb-lint/main/docs/images/console-run-detail.png)

![历史记录与健康分趋势](https://raw.githubusercontent.com/Duron204/kb-lint/main/docs/images/console-history.png)

## 隐私提醒

报告、导出、修复队列与判官缓存包含知识库原文片段，**请勿公开上传**到 Issue、截图或示例仓库；分享前请先脱敏或打码。全程本地运行，无云端 API 调用；Web 控制台 v0.1 没有登录鉴权，默认只监听本机，不要暴露到公网。

## 已知局限

- 判官准确率评测尚未完成（脚本已提供，可自行用本地 Ollama 复现）。
- v0.1 不做答案质量评测、幻觉检测与知识图谱。
- 检索日志、语义候选召回（embedding）与 PDF / DOCX 解析计划放到后续版本。

## 反馈

欢迎提 Issue：误报 / 漏报请使用对应模板并附脱敏片段；也欢迎提供可公开的脱敏真实知识库样本。
