"""Web API 请求模型与源/阈值配置校验辅助函数。"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from kblint.config import SourceConfig, Thresholds
from kblint.gate import VALID_FAIL_ON
from kblint.server.paths import resolve_allowed


class SourcePayload(BaseModel):
    """``POST /api/sources/test`` 与 ``POST /api/runs`` 的源配置请求体。"""

    model_config = ConfigDict(extra="forbid")

    type: Literal["files", "dify", "qdrant"] = "files"
    path: str = "."
    base_url: str | None = None
    dataset_id: str | None = None
    api_key: str | None = None
    url: str | None = None
    collection: str | None = None
    text_field: str = "page_content"
    field_map: dict = Field(default_factory=dict)
    required_metadata: list[str] = Field(default_factory=list)


class JudgePayload(BaseModel):
    """判官配置请求体。"""

    model_config = ConfigDict(extra="forbid")

    model: str = "qwen3:4b"
    base_url: str | None = None


class ThresholdsPayload(BaseModel):
    """门禁阈值请求体。"""

    model_config = ConfigDict(extra="forbid")

    fail_under: int | None = None
    fail_on: str = "critical"
    fail_on_unverified: bool = False
    fail_on_empty: bool = True


class RunRequest(BaseModel):
    """``POST /api/runs`` 的请求体。"""

    model_config = ConfigDict(extra="forbid")

    source: SourcePayload
    judge: JudgePayload | None = None
    thresholds: ThresholdsPayload = Field(default_factory=ThresholdsPayload)
    max_candidates: int = 200
    judge_max_pairs: int = 100


class SourceValidationError(ValueError):
    """源或阈值配置校验失败（中文消息，直接作为 400 详情返回）。"""


def validate_http_url(value: str, *, label: str) -> str:
    """校验外部服务 URL：仅允许 http/https，禁止内嵌用户名/密码与空白字符。"""
    if any(ch.isspace() for ch in value):
        raise SourceValidationError(f"{label} 不能包含空白字符")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise SourceValidationError(f"{label} 必须以 http:// 或 https:// 开头")
    if parsed.username is not None or parsed.password is not None:
        raise SourceValidationError(f"{label} 不能内嵌用户名或密码")
    if not parsed.hostname:
        raise SourceValidationError(f"{label} 缺少主机名")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise SourceValidationError(f"{label} 端口无效") from exc
    return value


def build_source_config(
    payload: SourcePayload, roots: Sequence[Path]
) -> tuple[SourceConfig, str | None]:
    """校验请求中的源配置并返回 ``(SourceConfig, api_key)``。

    ``files`` 会校验目录位于白名单内且存在（``PathNotAllowedError`` 原样上抛）；
    ``dify`` 的 API key 优先取请求体，其次读环境变量 ``DIFY_API_KEY``。
    """
    if payload.type == "files":
        resolved = resolve_allowed(payload.path, roots)
        if not resolved.exists():
            raise SourceValidationError(f"本地目录不存在：{payload.path}")
        return (
            SourceConfig(
                type="files",
                path=str(resolved),
                required_metadata=list(payload.required_metadata),
            ),
            None,
        )
    if payload.type == "dify":
        if not payload.dataset_id:
            raise SourceValidationError("dify 源需要 dataset_id")
        if payload.base_url is not None:
            validate_http_url(payload.base_url, label="dify base_url")
        api_key = payload.api_key or os.environ.get("DIFY_API_KEY")
        config = SourceConfig(
            type="dify",
            base_url=payload.base_url,
            dataset_id=payload.dataset_id,
        )
        return config, api_key
    if payload.type == "qdrant":
        if not payload.url or not payload.collection:
            raise SourceValidationError("qdrant 源需要 url 与 collection")
        validate_http_url(payload.url, label="qdrant url")
        config = SourceConfig(
            type="qdrant",
            url=payload.url,
            collection=payload.collection,
            text_field=payload.text_field,
            field_map=dict(payload.field_map),
            required_metadata=list(payload.required_metadata),
        )
        return config, None
    raise SourceValidationError(f"不支持的 source.type：{payload.type}")


def build_thresholds(payload: ThresholdsPayload) -> Thresholds:
    """校验并构造门禁阈值；``fail_on`` 或 ``fail_under`` 非法时抛出 ``SourceValidationError``。"""
    if payload.fail_on not in VALID_FAIL_ON:
        raise SourceValidationError(f"无效的 fail_on 值：{payload.fail_on}")
    if payload.fail_under is not None and not 0 <= payload.fail_under <= 100:
        raise SourceValidationError("fail_under 必须在 0–100 之间")
    return Thresholds(
        fail_under=payload.fail_under,
        fail_on=payload.fail_on,
        fail_on_unverified=payload.fail_on_unverified,
        fail_on_empty=payload.fail_on_empty,
    )


def validate_run_request(req: RunRequest) -> None:
    """校验体检请求中的数值上限；非法时抛出 ``SourceValidationError``。"""
    if req.max_candidates < 0:
        raise SourceValidationError("max_candidates 必须大于等于 0")
    if req.judge_max_pairs < 0:
        raise SourceValidationError("judge_max_pairs 必须大于等于 0")
    if req.judge is not None and req.judge.base_url is not None:
        validate_http_url(req.judge.base_url, label="judge base_url")
