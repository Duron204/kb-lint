# 发布检查清单（v0.1.1）

> 按顺序人工执行。前置条件：`main` 上已包含 README、LICENSE、`eval/`、`kblint.example.yaml`、`action.yml`、`.github/workflows/ci.yml`、`.github/workflows/release.yml`、Issue / PR 模板，CI 全绿，本地 `pytest -q` 与 `ruff check src tests eval scripts` 通过。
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

## 2. 配置 GitHub Environment `pypi` 与 PyPI Trusted Publisher（可选，当前默认跳过）

`release.yml` 的 `publish-pypi` job 带 `if: ${{ vars.PUBLISH_PYPI == 'true' }}`，**未设置变量时自动跳过**，不影响 GitHub Release。准备发布 PyPI 时再执行本节：

1. 打开 `https://github.com/Duron204/kb-lint/settings/environments`，点 **New environment**，名称填 `pypi`（必须与 `release.yml` 里 `publish-pypi` job 的 `environment: pypi` 完全一致），保存。不需要加 Required reviewers（加了会让 tag 发布卡在人工审批）。
2. 登录 PyPI，进入 **Your account → Publishing → Add a new pending publisher**（trusted publisher 与 GitHub Actions OIDC 配合，不需要也不应该把 PyPI API token 放进 GitHub Secrets）：
   - Publisher：`GitHub`
   - PyPI Project Name：`kblint`
   - Owner：`Duron204`
   - Repository name：`kb-lint`
   - Workflow name：`release.yml`
   - Environment name：`pypi`
3. 点 **Add** 保存。
4. 打开 `https://github.com/Duron204/kb-lint/settings/variables/actions`，新建 Repository variable `PUBLISH_PYPI` = `true`。
5. 自检：确认 `release.yml` 中 `publish-pypi` job 有 `environment: pypi`、`permissions: {id-token: write}` 与 `PUBLISH_PYPI` 条件，且只发布 `dist/*.whl`（不发布缺前端产物的 sdist）。

## 3. 配置 GHCR 包可见性（首次推送后做）

1. 首次打 tag 发布后，打开 `https://github.com/Duron204?tab=packages`。
2. 进入 `ghcr.io/duron204/kb-lint` 包 → **Package settings** → **Danger Zone** → **Change visibility** → 选 **Public** 并确认。
   - 仓库是 Public 不会自动让 GHCR 包公开；不设 Public 的话别人 `docker pull ghcr.io/duron204/kb-lint:0.1.1` 会 403。
3. 验证匿名拉取（先 `docker logout ghcr.io` 再执行）：

```bash
docker pull ghcr.io/duron204/kb-lint:0.1.1
docker pull ghcr.io/duron204/kb-lint:latest
```

## 4. 填写 GitHub 仓库 About、topics 与 labels

在仓库首页右侧 **About**（齿轮图标）或命令行设置：

- **Description**（About 文案）：

  > 本地优先的 RAG 知识库质量体检与 CI 门禁：7 类确定性规则 + 本地 Ollama 小模型判官，中文报告、修复队列、Web 控制台与 GitHub Action。Local-first RAG knowledge-base linter & CI gate.

- **Website**：`https://github.com/Duron204/kb-lint#readme`
- **Topics**（共 17 个）：`rag`、`knowledge-base`、`linter`、`ci`、`github-actions`、`ollama`、`local-llm`、`llm`、`evaluation`、`quality-gate`、`chinese`、`dify`、`qdrant`、`ragas`、`sarif`、`python`、`documentation-quality`
- **Labels**：确认 Issue 表单引用的标签都存在：`bug`（`bug_report.yml`）、`false-positive`（`false_positive.yml`）、`enhancement`（`feature_request.yml`）；缺失时在 `https://github.com/Duron204/kb-lint/labels` 补建（或 `gh label create bug`、`gh label create false-positive`、`gh label create enhancement`）。

命令行等价写法（gh CLI 已登录时）：

```bash
gh repo edit Duron204/kb-lint \
  --description "本地优先的 RAG 知识库质量体检与 CI 门禁：7 类确定性规则 + 本地 Ollama 小模型判官，中文报告、修复队列、Web 控制台与 GitHub Action。Local-first RAG knowledge-base linter & CI gate." \
  --homepage "https://github.com/Duron204/kb-lint#readme" \
  --add-topic rag,knowledge-base,linter,ci,github-actions,ollama,local-llm,llm,evaluation,quality-gate,chinese,dify,qdrant,ragas,sarif,python,documentation-quality
```

- **Social preview**（Settings → General → Social preview）：上传 `docs/images/social-preview.png`（1280×640，由 `scripts/make_social_preview.py` 生成），分享链接时显示预览卡片。

## 5. 打 tag 发布 v0.1.1

在主检出的 `main`（且与远端同步）执行：

```bash
git tag v0.1.1
git push origin v0.1.1
```

`release.yml` 由 `push.tags: ["v*"]` 触发，四个 job 依次为：`build` → `publish-pypi`（默认因 `PUBLISH_PYPI` 未设置而跳过）与 `docker`（needs `build`，推 GHCR）→ `github-release`（needs `docker`，用 `gh release create ... --notes-file "docs/launch/release-notes-${GITHUB_REF_NAME}.md"` 附带 wheel 与发布说明）。GitHub Action 会从本 Release 的 wheel 资产安装 `kblint`，因此 Release 必须先于 Marketplace 上架完成。

查看进度：

```bash
gh run list --workflow release.yml --limit 5
gh run watch
```

## 6. 发布 GitHub Marketplace（Action）

前置条件：仓库 Public、根目录唯一 `action.yml` 且含 `branding` 与 `author`、`name: KB Lint` 唯一、已发布非 prerelease 的 SemVer tag（本版本为 `v0.1.1`）、**账号已开启 2FA**（GitHub Marketplace 强制要求，Settings → Password and authentication 里开启），并同意 GitHub Marketplace Developer Agreement。

1. 打开 `https://github.com/Duron204/kb-lint/releases/edit/v0.1.1`（或 Releases → v0.1.1 → 铅笔图标编辑）。
2. 勾选 **Publish this Action to the GitHub Marketplace**；首次需要同意 Marketplace Developer Agreement（可能要求输入 2FA 验证码）。
3. 选择分类：Primary category 选 **Code quality**，Secondary categories 可选 **Continuous integration** 与 **Security**。
4. 保存后确认 Marketplace 页面可访问（从仓库首页或 Release 页的 Marketplace 链接进入，通常是 `https://github.com/marketplace/actions/kb-lint`）。
5. 上架成功并确认链接后，再把 Marketplace 徽章加到 README 顶部（未上架前不要加，避免死链）。
6. 后续维护：修 bug 打 `v0.1.2` 等新 tag；如需浮动主版本 tag（`v0` / `v1`），用 annotated tag 指向对应 commit 并推送。

## 7. 发布后核对项

逐项确认，全部打勾才算 v0.1.1 发布完成：

- [ ] `release.yml` 中 `build`、`docker`、`github-release` 成功；`publish-pypi` 为 skipped（或已配置 PyPI 时为 success）。
- [ ] PyPI（可选，仅当已配置并设置 `PUBLISH_PYPI=true`）页面 `https://pypi.org/project/kblint/0.1.1/` 可见，且只有 wheel，无缺前端产物的 sdist。
- [ ] 全新环境可安装并启动（PyPI 未发布时用 release wheel）：

  ```bash
  python -m pip install "https://github.com/Duron204/kb-lint/releases/download/v0.1.1/kblint-0.1.1-py3-none-any.whl"
  kblint version            # 应输出 kblint 0.1.1
  kblint serve              # 打开 http://127.0.0.1:8000 能看到 Web 控制台（静态前端已随 wheel 分发）
  ```

- [ ] Docker 镜像可拉取并启动（步骤 3 已把包设为 Public）：

  ```bash
  docker pull ghcr.io/duron204/kb-lint:0.1.1
  docker pull ghcr.io/duron204/kb-lint:latest
  cp -r examples/dirty-kb ./docs/dirty-kb
  docker compose up -d
  # 打开 http://localhost:8000 → 新建体检 → 根目录选 /data/docs → 相对路径填 dirty-kb → 能看到报告
  ```

- [ ] `https://github.com/Duron204/kb-lint/releases/tag/v0.1.1` 存在，Release 附带 `kblint-0.1.1-py3-none-any.whl`，正文来自 `docs/launch/release-notes-v0.1.1.md`（`release.yml` 的 `github-release` job 用 `--notes-file` 自动写入，含实测数据口径与截图）。
- [ ] `action.yml` 中 `uses: Duron204/kb-lint@v0.1.1` 可被外部仓库引用（可在一个测试仓库或分支里跑一次示例 workflow）。
- [ ] GitHub Marketplace 已上架：Marketplace 页面可访问，图标（shield / green）、分类与 README 正常显示。
- [ ] 仓库 About 的 Description / Website / Topics、`false-positive` 标签与 Social preview 已设置。
- [ ] README 徽章与三张截图正常显示，`docs/launch/validation.md`、`docs/launch/launch-posts.md` 链接可打开。
- [ ] Issue 模板（Bug 报告、误报 / 漏报反馈、功能建议）在 New issue 页面可见。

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
