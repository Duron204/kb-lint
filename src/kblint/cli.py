"""kblint 命令行入口：``version`` / ``init`` / ``check``。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated

import typer
import typer.rich_utils as typer_rich

from kblint import __version__
from kblint.config import (
    DEFAULT_CONFIG_FILENAME,
    ConfigError,
    KblintConfig,
    SourceConfig,
    Thresholds,
    load_config,
)
from kblint.connectors import ConnectorError, build_source
from kblint.gate import VALID_FAIL_ON, gate_failure_reasons, judge_all_failed
from kblint.judge import Judge, JudgeUnavailableError, OllamaJudge
from kblint.judge.cache import Cache
from kblint.models import Report
from kblint.pipeline import run_check
from kblint.report import render_fix_queue, render_html, to_json, to_sarif

app = typer.Typer(help="kblint —— 本地优先的 RAG 知识库体检工具")
# 帮助表格固定按 120 列排版：窄终端（如 80 列）下也不会把选项说明截断成“…”
typer_rich.MAX_WIDTH = 120

DEFAULT_JUDGE_BASE_URL = "http://localhost:11434"
DEFAULT_JUDGE_MAX_PAIRS = 100
CACHE_PATH = Path(".kblint/cache.json")

SAMPLE_CONFIG = """\
# kblint 配置文件示例（由 `kblint init` 生成）
# 未列出的配置项使用默认值。

# 知识库来源：files 为本地目录（默认 "."，扫描时自动跳过隐藏目录与
# node_modules / .venv / venv / __pycache__ 等依赖目录）；
# 远端来源示例：
#   type: dify（需要 dataset_id 与 API key（DIFY_API_KEY 或 --api-key）；
#               base_url 可选，默认 http://localhost/v1）
#   type: qdrant（需要 url 与 collection）
source:
  type: files
  path: .
  # required_metadata: []   # 要求每篇文档必须具备的元数据字段
  # field_map: {}           # 远端字段名映射

# 判官（可选）：默认关闭，取消注释后启用本地 Ollama 复核
# judge:
#   provider: ollama
#   model: qwen3:4b
#   # base_url 不写时优先读环境变量 OLLAMA_BASE_URL，再回退 http://localhost:11434；
#   # 容器内请保持不写，让 docker compose 的 OLLAMA_BASE_URL 生效
#   max_pairs: 100

# 退出码阈值
thresholds:
  fail_under: null      # 低于该健康分即退出 1，例如 80；null 表示不启用
  fail_on: critical     # critical / major / minor / never
  fail_on_unverified: false
  fail_on_empty: true   # 空知识库（0 篇文档）视为未通过；false 等价于 --allow-empty

# 规则参数（以下均为默认值）
rules:
  chunk_max_chars: 500
  chunk_overlap: 50
  stale_max_age_days: 365
  near_duplicate_threshold: 0.8
  paraphrase_min_similarity: 0.55

# 单次检查最多列出的候选对数（送判官复核上限见 judge.max_pairs / --judge-max-pairs）
max_candidates: 200

# 禁用的规则编号，例如 ["KB-NOI-003"]
disable: []

# 单条规则的严重度覆盖，例如 {KB-DUP-001: minor}
severity: {}
"""


def _resolve_thresholds(
    config: KblintConfig,
    fail_under: int | None,
    fail_on: str | None,
    fail_on_unverified: bool | None,
    allow_empty: bool = False,
) -> tuple[int | None, str, bool, bool]:
    """合并 CLI 与配置的阈值（CLI 显式值优先），并校验 ``fail_on``。"""
    resolved_fail_on = fail_on if fail_on is not None else config.thresholds.fail_on
    if resolved_fail_on not in VALID_FAIL_ON:
        raise ConfigError(
            f"无效的 fail_on 值：{resolved_fail_on}（应为 critical、major、minor 或 never）"
        )
    resolved_fail_under = (
        fail_under if fail_under is not None else config.thresholds.fail_under
    )
    resolved_fail_on_unverified = (
        fail_on_unverified
        if fail_on_unverified is not None
        else config.thresholds.fail_on_unverified
    )
    resolved_fail_on_empty = (
        False if allow_empty else config.thresholds.fail_on_empty
    )
    return (
        resolved_fail_under,
        resolved_fail_on,
        resolved_fail_on_unverified,
        resolved_fail_on_empty,
    )


def _resolve_source(
    config: KblintConfig,
    source_value: str | None,
    base_url: str | None,
    dataset_id: str | None,
    url: str | None,
    collection: str | None,
) -> SourceConfig:
    """解析知识库来源：CLI 覆盖 > 配置 > 默认当前目录。"""
    if source_value is None:
        base = config.source.model_copy() if config.source is not None else SourceConfig()
    elif source_value in {"dify", "qdrant"}:
        if config.source is not None and config.source.type == source_value:
            base = config.source.model_copy()
        else:
            base = SourceConfig(type=source_value)
    else:
        if config.source is not None and config.source.type == "files":
            base = config.source.model_copy()
        else:
            base = SourceConfig()
        base.path = source_value

    if base_url is not None:
        base.base_url = base_url
    if dataset_id is not None:
        base.dataset_id = dataset_id
    if url is not None:
        base.url = url
    if collection is not None:
        base.collection = collection

    if base.type == "dify" and not base.dataset_id:
        raise ConfigError("dify 源需要 --dataset-id")
    if base.type == "qdrant" and (not base.url or not base.collection):
        raise ConfigError("qdrant 源需要 --url 与 --collection")
    return base


def _source_label(source: SourceConfig) -> str:
    """生成报告中的来源标签：``files:<path>`` / ``dify:<dataset_id>`` / ``qdrant:<collection>``。"""
    if source.type == "files":
        return f"files:{source.path}"
    if source.type == "dify":
        return f"dify:{source.dataset_id}"
    if source.type == "qdrant":
        return f"qdrant:{source.collection}"
    return f"{source.type}:{source.path}"


def _resolve_judge(
    config: KblintConfig,
    *,
    no_judge: bool,
    judge_spec: str | None,
    judge_base_url: str | None,
    judge_max_pairs: int | None,
) -> Judge | None:
    """按优先级解析判官；确定性模式返回 ``None`` 且不触碰缓存。"""
    cli_model: str | None = None
    disable_judge = judge_spec == "none"
    if judge_spec is not None and not disable_judge:
        if judge_spec.startswith("ollama:"):
            model = judge_spec[len("ollama:") :].strip()
            if model:
                cli_model = model
        if cli_model is None:
            raise ConfigError(f"无效的 --judge 值：{judge_spec}（应为 none 或 ollama:<model>）")

    if no_judge or disable_judge:
        return None
    config_judge = config.judge
    if cli_model is None and config_judge is None:
        return None
    if config_judge is not None and config_judge.provider != "ollama":
        raise ConfigError(
            f"不支持的判官 provider：{config_judge.provider}（当前仅支持 ollama）"
        )

    model = cli_model if cli_model is not None else config_judge.model
    config_base_url = (
        config_judge.base_url
        if config_judge is not None and "base_url" in config_judge.model_fields_set
        else None
    )
    base_url = (
        judge_base_url
        or config_base_url
        or os.environ.get("OLLAMA_BASE_URL")
        or DEFAULT_JUDGE_BASE_URL
    )
    max_pairs = (
        judge_max_pairs
        if judge_max_pairs is not None
        else (
            config_judge.max_pairs
            if config_judge is not None
            else DEFAULT_JUDGE_MAX_PAIRS
        )
    )
    return OllamaJudge(
        model=model,
        base_url=base_url,
        max_pairs=max_pairs,
        cache=Cache(CACHE_PATH),
    )


def _write_output(path: Path, text: str) -> None:
    """以 UTF-8 写出文件，必要时创建父目录。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _format_judge_status(report: Report) -> str:
    meta = report.judge_meta
    if not meta.enabled:
        return "判官：未启用（确定性模式）"
    return (
        f"判官：已启用（模型 {meta.model}，复核 {meta.pairs_judged} 对，"
        f"失败 {meta.pairs_failed} 对，未复核 {meta.pairs_unreviewed} 对，"
        f"缓存命中 {meta.cache_hits} 次）"
    )


@app.command()
def version() -> None:
    """打印版本号。"""
    typer.echo(f"kblint {__version__}")


@app.command()
def serve(
    host: Annotated[
        str, typer.Option("--host", help="监听地址（默认仅本机）")
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="监听端口")] = 8000,
) -> None:
    """启动本地 Web 控制台（FastAPI + 前端静态产物）。"""
    if host not in {"127.0.0.1", "localhost", "::1"}:
        typer.echo(
            f"警告：正在监听 {host}:{port}（非本机回环地址）。"
            "Web 控制台没有登录鉴权，请勿暴露到公网。",
            err=True,
        )
    import uvicorn

    from kblint.server.app import create_app

    uvicorn.run(create_app(), host=host, port=port)


@app.command()
def init(
    path: Annotated[
        Path, typer.Option("--path", help="配置文件输出路径")
    ] = Path(DEFAULT_CONFIG_FILENAME),
) -> None:
    """生成带注释的示例 kblint.yaml。"""
    if path.exists() or path.is_symlink():
        typer.echo(f"错误：配置文件已存在，未覆盖：{path}", err=True)
        raise typer.Exit(1)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SAMPLE_CONFIG, encoding="utf-8")
    except OSError as exc:
        typer.echo(f"错误：无法写入配置文件：{path}：{exc}", err=True)
        raise typer.Exit(2)
    typer.echo(f"已生成示例配置：{path}")


@app.command()
def check(
    source: Annotated[
        str | None,
        typer.Option("--source", help="本地目录或 chunks.jsonl 路径，或关键字 dify / qdrant"),
    ] = None,
    base_url: Annotated[
        str | None, typer.Option("--base-url", help="dify 源服务地址")
    ] = None,
    dataset_id: Annotated[
        str | None, typer.Option("--dataset-id", help="dify 数据集 id")
    ] = None,
    api_key: Annotated[
        str | None,
        typer.Option("--api-key", help="dify API Key（缺省读环境变量 DIFY_API_KEY）"),
    ] = None,
    url: Annotated[str | None, typer.Option("--url", help="qdrant 服务地址")] = None,
    collection: Annotated[
        str | None, typer.Option("--collection", help="qdrant 集合名")
    ] = None,
    judge: Annotated[
        str | None, typer.Option("--judge", help="ollama:<model> 或 none")
    ] = None,
    no_judge: Annotated[
        bool, typer.Option("--no-judge", help="禁用判官，仅运行确定性规则")
    ] = False,
    judge_base_url: Annotated[
        str | None,
        typer.Option("--judge-base-url", help="Ollama 服务地址（默认 OLLAMA_BASE_URL）"),
    ] = None,
    out: Annotated[
        Path, typer.Option("--out", help="HTML 报告输出路径")
    ] = Path("kblint-report.html"),
    json_path: Annotated[
        Path, typer.Option("--json", help="JSON 报告输出路径")
    ] = Path("report.json"),
    fix_queue: Annotated[
        Path, typer.Option("--fix-queue", help="修复队列输出路径")
    ] = Path("fix-queue.md"),
    sarif: Annotated[
        Path | None, typer.Option("--sarif", help="可选：SARIF 报告输出路径")
    ] = None,
    fail_under: Annotated[
        int | None, typer.Option("--fail-under", help="健康分低于该值时退出 1")
    ] = None,
    fail_on: Annotated[
        str | None,
        typer.Option("--fail-on", help="critical / major / minor / never"),
    ] = None,
    fail_on_unverified: Annotated[
        bool | None,
        typer.Option(
            "--fail-on-unverified/--no-fail-on-unverified",
            help="存在待复核问题时退出 1",
        ),
    ] = None,
    allow_empty: Annotated[
        bool,
        typer.Option(
            "--allow-empty",
            help="空知识库不按门禁失败处理（默认 fail_on_empty 为开）",
        ),
    ] = False,
    max_candidates: Annotated[
        int | None, typer.Option("--max-candidates", help="最多列出的候选对数")
    ] = None,
    judge_max_pairs: Annotated[
        int | None, typer.Option("--judge-max-pairs", help="最多送判官复核的候选对数")
    ] = None,
    config: Annotated[
        Path | None, typer.Option("--config", help="配置文件路径（默认 kblint.yaml）")
    ] = None,
) -> None:
    """检查知识库并写出 HTML / JSON / 修复队列（可选 SARIF）报告。"""
    try:
        cfg = load_config(config)
        (
            resolved_fail_under,
            resolved_fail_on,
            resolved_fail_on_unverified,
            resolved_fail_on_empty,
        ) = _resolve_thresholds(
            cfg, fail_under, fail_on, fail_on_unverified, allow_empty
        )
        resolved_max_candidates = (
            max_candidates if max_candidates is not None else cfg.max_candidates
        )

        resolved_source = _resolve_source(
            cfg, source, base_url, dataset_id, url, collection
        )
        cfg = cfg.model_copy(
            update={
                "max_candidates": resolved_max_candidates,
                "source": resolved_source,
            }
        )
        resolved_api_key = (
            api_key
            if api_key is not None
            else os.environ.get(resolved_source.api_key_env or "DIFY_API_KEY")
        )
        resolved_judge = _resolve_judge(
            cfg,
            no_judge=no_judge,
            judge_spec=judge,
            judge_base_url=judge_base_url,
            judge_max_pairs=judge_max_pairs,
        )
        connector = build_source(resolved_source, cfg.rules, api_key=resolved_api_key)
        documents = connector.fetch()
        report = run_check(
            documents,
            cfg,
            resolved_judge,
            source_label=_source_label(resolved_source),
        )
    except (ConfigError, ConnectorError, JudgeUnavailableError) as exc:
        typer.echo(f"错误：{exc}", err=True)
        raise typer.Exit(2)

    resolved_thresholds = Thresholds(
        fail_under=resolved_fail_under,
        fail_on=resolved_fail_on,
        fail_on_unverified=resolved_fail_on_unverified,
        fail_on_empty=resolved_fail_on_empty,
    )
    reasons = gate_failure_reasons(report, resolved_thresholds)
    report = report.model_copy(
        update={"gate_passed": not reasons, "gate_reasons": reasons}
    )
    outputs: list[tuple[Path, str]] = [
        (out, render_html(report)),
        (json_path, to_json(report)),
        (fix_queue, render_fix_queue(report)),
    ]
    if sarif is not None:
        outputs.append(
            (sarif, json.dumps(to_sarif(report), ensure_ascii=False, indent=2))
        )
    current_path = outputs[0][0]
    try:
        for path, text in outputs:
            current_path = path
            _write_output(path, text)
    except OSError as exc:
        typer.echo(f"错误：无法写出报告：{current_path}：{exc}", err=True)
        raise typer.Exit(2)
    written = [path for path, _ in outputs]

    typer.echo(
        f"体检完成：{report.source_label} 健康分 {report.score}/100，"
        f"已确认 {report.stats.confirmed} 项，待复核 {report.stats.unverified} 项"
    )
    typer.echo(_format_judge_status(report))
    typer.echo("输出文件：")
    for written_path in written:
        typer.echo(f"  {written_path}")
    if report.stats.documents == 0:
        typer.echo(
            "注意：未发现任何文档（.md/.txt 或 chunks.jsonl），健康分不代表知识库质量",
            err=True,
        )

    if judge_all_failed(report):
        typer.echo("错误：判官调用全部失败，无法给出可信结果", err=True)
        raise typer.Exit(2)

    if reasons:
        typer.echo("门禁未通过：" + "；".join(reasons), err=True)
        raise typer.Exit(1)
