# 发布检查清单（v0.1.0）

> 按顺序人工执行。前置条件：`main` 上已包含 README、LICENSE、`eval/`、`kblint.example.yaml`、`.github/workflows/ci.yml`、`.github/workflows/release.yml`、Issue / PR 模板，CI 全绿，本地 `pytest -q` 与 `ruff check src tests eval scripts` 通过。
> 隐私底线：任何报告、修复队列、`.kblint/cache.json` 与未脱敏知识库原文都**不得**提交或公开上传。

## 1. 创建 GitHub 仓库并推送 `main`

1. 在 GitHub 新建仓库：
   - Owner：`Duron204`
   - Repository name：`kb-lint`
   - 可见性：**Public**
   - License：**MIT**（仓库里已有 `LICENSE`，初始化时不要额外生成文件）
   - 不要勾选 README / .gitignore 模板（避免与已有提交冲突）
2. 在本地主检出（`main`）确认干净并推送：

```bash
git checkout main
git pull --ff-only          # 若只是本地 main 可跳过
git status                  # 应为 clean
git remote add origin https://github.com/Duron204/kb-lint.git
# 若已存在 origin：git remote set-url origin https://github.com/Duron204/kb-lint.git
git push -u origin main
```

3. 到 GitHub 仓库确认：`README.md` 正常渲染、`LICENSE` 显示 MIT、Actions 里 `CI` 工作流在 `main` 上跑绿（`python` 3.11 / 3.12、`web`、`package` 三个 job）。

## 2. 配置 GitHub Environment `pypi`

1. 打开 `https://github.com/Duron204/kb-lint/settings/environments`。
2. 点 **New environment**，名称填 `pypi`（必须与 `release.yml` 里 `publish-pypi` job 的 `environment: pypi` 完全一致），保存。
3. 本清单不需要加 Required reviewers（加了会让 tag 发布卡在人工审批）；如需保护分支 / tag，后续再加。

## 3. 配置 PyPI Trusted Publisher（首次用 Pending Publisher）

> 这一节在 PyPI 侧添加的是 trusted publisher（受信任发布者），与 GitHub Actions 的 OIDC 配合；后续轮换或迁移时名称保持一致。

1. 登录 PyPI，进入 **Your account → Publishing → Add a new pending publisher**。
2. 填写（逐字一致，区分大小写）：
   - Publisher：`GitHub`
   - PyPI Project Name：`kblint`
   - Owner：`Duron204`
   - Repository name：`kb-lint`
   - Workflow name：`release.yml`
   - Environment name：`pypi`
3. 点 **Add** 保存。说明：`release.yml` 的 `publish-pypi` job 使用 OIDC（`permissions: id-token: write`）调用 `pypa/gh-action-pypi-publish`，不需要也不应该配置 PyPI API token 到 GitHub Secrets。首次成功发布后，PyPI 侧会显示为项目的 Trusted Publisher。
4. 自检：确认 `release.yml` 中 `publish-pypi` job 有 `environment: pypi` 与 `permissions: {id-token: write}`，且只发布 `dist/*.whl`（不发布缺前端产物的 sdist）。

## 4. 配置 GHCR 包可见性（首次推送后做）

1. 首次打 tag 发布后，打开 `https://github.com/Duron204?tab=packages`。
2. 进入 `ghcr.io/duron204/kb-lint` 包 → **Package settings** → **Danger Zone** → **Change visibility** → 选 **Public** 并确认。
   - 仓库是 Public 不会自动让 GHCR 包公开；不设 Public 的话别人 `docker pull ghcr.io/duron204/kb-lint:0.1.0` 会 403。
3. 验证匿名拉取（先 `docker logout ghcr.io` 再执行）：

```bash
docker pull ghcr.io/duron204/kb-lint:0.1.0
docker pull ghcr.io/duron204/kb-lint:latest
```

## 5. 填写 GitHub 仓库 About 与 topics

在仓库首页右侧 **About**（齿轮图标）或命令行设置：

- **Description**（About 文案）：

  > 本地优先的 RAG 知识库质量体检 + CI 门禁：7 类确定性规则 + 本地 Ollama 判官，中文报告、修复队列、Web 控制台与一键 Docker

- **Website**：`https://github.com/Duron204/kb-lint#readme`
- **Topics**（逐个添加，共 10 个）：
  - `rag`
  - `knowledge-base`
  - `dify`
  - `qdrant`
  - `ollama`
  - `llm`
  - `evaluation`
  - `quality-gate`
  - `chinese`
  - `ragas`

命令行等价写法（gh CLI 已登录时）：

```bash
gh repo edit Duron204/kb-lint \
  --description "本地优先的 RAG 知识库质量体检 + CI 门禁：7 类确定性规则 + 本地 Ollama 判官，中文报告、修复队列、Web 控制台与一键 Docker" \
  --add-topic rag,knowledge-base,dify,qdrant,ollama,llm,evaluation,quality-gate,chinese,ragas
```

## 6. 打 tag 发布 v0.1.0

在主检出的 `main`（且与远端同步）执行：

```bash
git tag v0.1.0
git push origin v0.1.0
```

`release.yml` 由 `push.tags: ["v*"]` 触发，四个 job 依次为：`build` → `publish-pypi`（needs `build`，Environment `pypi`，OIDC `id-token: write`）与 `docker`（needs `build`，推 GHCR）→ `github-release`（needs `publish-pypi`、`docker`，用 `gh release create` 附带 wheel）。

查看进度：

```bash
gh run list --workflow release.yml --limit 5
gh run watch
```

## 7. 发布后核对项

逐项确认，全部打勾才算 v0.1.0 发布完成：

- [ ] `release.yml` 四个 job 全绿：`build`、`publish-pypi`、`docker`、`github-release`。
- [ ] PyPI 页面 `https://pypi.org/project/kblint/0.1.0/` 可见，且只有 wheel（`kblint-0.1.0-py3-none-any.whl`），无缺前端产物的 sdist。
- [ ] 全新环境可安装并启动：

  ```bash
  pipx install kblint==0.1.0
  kblint version            # 应输出 kblint 0.1.0
  kblint serve              # 打开 http://127.0.0.1:8000 能看到 Web 控制台（静态前端已随 wheel 分发）
  ```

- [ ] Docker 镜像可拉取并启动（步骤 4 已把包设为 Public）：

  ```bash
  docker pull ghcr.io/duron204/kb-lint:0.1.0
  docker pull ghcr.io/duron204/kb-lint:latest
  cp -r examples/dirty-kb ./docs/dirty-kb
  docker compose up -d
  # 打开 http://localhost:8000 → 新建体检 → 根目录选 /data/docs → 相对路径填 dirty-kb → 能看到报告
  ```

- [ ] `https://github.com/Duron204/kb-lint/releases/tag/v0.1.0` 存在，自动生成的 Release 附带 `kblint-0.1.0-py3-none-any.whl`，Release notes 正常生成。注意：`release.yml` 的 `github-release` job 只执行 `gh release create ... dist/*.whl --generate-notes`，**只附 wheel 和自动说明，不会自动附截图或实测数据摘要**。
- [ ] （手动步骤）在 GitHub 网页上编辑该 Release 正文：可直接粘贴 [`docs/launch/release-notes-v0.1.0.md`](release-notes-v0.1.0.md) 的内容（含实测数据摘要与口径：自建合成集、非第三方基准，不写未实测的判官准确率数字），并在正文开头附上 `docs/images/` 的三张截图（`console-new-run.png`、`console-run-detail.png`、`console-history.png`）。
- [ ] README 首屏截图正常显示，`docs/launch/validation.md`、`docs/launch/launch-posts.md` 链接可打开。
- [ ] Issue 模板（Bug 报告、误报 / 漏报反馈、功能建议）在 New issue 页面可见。
- [ ] 仓库 Labels 中已创建 Issue 表单引用的标签：`bug`（`bug_report.yml`）、`false-positive`（`false_positive.yml`）、`enhancement`（`feature_request.yml`）；缺失时在 `https://github.com/Duron204/kb-lint/labels` 补建（或 `gh label create bug`、`gh label create false-positive`、`gh label create enhancement`）。

## 8. 上线后传播

按 `docs/launch/launch-posts.md` 的三处首发（合规分享，不刷屏）：

1. **掘金 / 公众号长文**《我把 RAG 知识库体检做成了一个开源工具》（大纲 + 摘要 + 截图已在 `launch-posts.md`）；
2. **V2EX 分享帖**（`分享创造` / `程序员` 节点）；
3. **Dify / RAGFlow 社区与 AI 交流群短帖**（100 字内版本，不刷屏）。

可选：英文 HN / Reddit r/Rag 短帖（看情况发一次）。发帖后把链接记入下方记录表；所有文案保留“自建合成集、非第三方基准”与“报告含原文请勿公开上传”的口径，不写未实测的判官准确率数字。

## 9. 指标记录与退出标准

| 时间点 | 记录日期 | GitHub ★ | 真实使用反馈数（issue / 私信 / 群反馈，非灌水） | 访问 / 浏览 / 评论观察 | 结论与动作 |
| --- | --- | ---: | ---: | --- | --- |
| 发布当日 | 待填 | 待填 | 待填 | 待填 | 完成三处首发，链接：待填 |
| 发布后 2 周 | 待填 | 待填 | 待填 | 待填 | 待填 |
| 2 周复盘后（如触发调整）再观察 2 周 | 待填 | 待填 | 待填 | 待填 | 待填 |
| 发布后 8 周 | 待填 | 待填 | 待填 | 待填 | 待填 |
| 3–6 个月长期 | 待填 | 待填 | 待填 | 待填 | 待填 |

判定规则：

- **发布后 2 周**：≥ 50★ **或** ≥ 10 条真实使用反馈 → 值得继续投入；
- 发布后 2 周：< 10★ **且**零反馈 → 写复盘：是曝光不够还是产品不对路（看浏览 / 评论 / 私信反馈），调整一次（再发帖 / 改首屏 / 补 Dify 教程）后再观察 2 周；
- **发布后 8 周**：仍无人用 → 承认这个方向没被需要：把已经做出来的引擎 / 判官 / 报告作为作品集能力展示，**停止投入并复盘**；
- **3–6 个月长期目标**：**50–200★** + 至少 5 个外部 issue / PR / 真实使用者（150–600★ 是上限期望，不是承诺）。

复盘要写清：浏览量 / 评论 / 私信数据、哪类帖子带来最多反馈、用户提到的具体阻塞（安装 / 报告可读性 / 误报 / 缺连接器），以及下一步是继续、调整还是停止。
