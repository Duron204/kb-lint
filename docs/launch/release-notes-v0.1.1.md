# KB Lint v0.1.1

> 补丁版本：检测规则与报告行为与 v0.1.0 相同；本版让 GitHub Action 开箱可用，并补全 GitHub Marketplace 上架信息。

## 本版变化

- **GitHub Action 可直接使用**：`action.yml` 补齐 `branding`（`shield` / `green`）与 `author`，名称统一为 `KB Lint`；安装步骤改为从本 Release 下载 `kblint-0.1.1-py3-none-any.whl`，不再依赖 PyPI。
- **示例 workflow 简化**：`examples/workflows/kblint.yml` 直接调用 `uses: Duron204/kb-lint@v0.1.1`，复制到你的仓库即可运行（扫描 `./docs`、健康分门槛 80、上传 SARIF 到 Code Scanning）。
- **README 与仓库资料**：新增 CI / Release / MIT / Python / GHCR 徽章；仓库补充 About 描述、topics 与 `false-positive` 标签。
- **发布流程**：`release.yml` 的 `publish-pypi` job 默认跳过，在仓库 Variables 设置 `PUBLISH_PYPI=true` 且配置好 PyPI Trusted Publisher 后再启用；GitHub Release 说明按 tag 自动读取 `docs/launch/release-notes-v<tag>.md`。

## 怎么用

```bash
# Docker Compose（推荐）
cp -r examples/dirty-kb ./docs/dirty-kb
docker compose up -d
# 打开 http://localhost:8000 → 新建体检 → 根目录选 /data/docs → 相对路径填 dirty-kb → 开始体检

# 或直接安装 release wheel（PyPI 发布前）
python -m pip install "https://github.com/Duron204/kb-lint/releases/download/v0.1.1/kblint-0.1.1-py3-none-any.whl"
kblint check --source ./docs --fail-under 80 --fail-on critical --sarif kblint.sarif
kblint serve
```

GitHub Actions 中使用：

```yaml
- name: Run kblint check
  uses: Duron204/kb-lint@v0.1.1
  with:
    source: files
    path: ./docs
    fail-under: "80"
    fail-on: critical
    sarif: kblint.sarif
```

容器镜像：`ghcr.io/duron204/kb-lint:0.1.1`、`ghcr.io/duron204/kb-lint:0.1`、`ghcr.io/duron204/kb-lint:latest`（Linux amd64）。

## 实测数据

检测规则与报告口径同 [v0.1.0](https://github.com/Duron204/kb-lint/releases/tag/v0.1.0)：自建合成集 `eval/goldset` 上确定性规则 precision / recall 均为 1.000；200 篇文档 / 1000 块无判官耗时 1.7 秒、健康分 94。以上为自建合成集，非第三方基准；判官（本地 Ollama）准确率评测尚未完成，不展示未实测数字。

![体检报告与问题详情](https://raw.githubusercontent.com/Duron204/kb-lint/main/docs/images/console-run-detail.png)

## 隐私提醒

报告、导出、修复队列与判官缓存包含知识库原文片段，**请勿公开上传**到 Issue、截图或示例仓库；分享前请先脱敏或打码。全程本地运行，无云端 API 调用；Web 控制台 v0.1 没有登录鉴权，默认只监听本机，不要暴露到公网。

## 反馈

误报 / 漏报请用 [误报反馈模板](https://github.com/Duron204/kb-lint/issues/new/choose)，附脱敏后的最小复现片段；其他问题直接提 Issue。
