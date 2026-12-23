"""kblint 配置模型与 `kblint.yaml` 加载。

字段名与 YAML key 保持英文；默认值对应设计规格中的默认阈值。
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from kblint.models import Severity

DEFAULT_CONFIG_FILENAME = "kblint.yaml"


class ConfigError(Exception):
    """配置文件缺失、无法读取或内容非法。"""


class SourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = "files"
    path: str = "."
    base_url: str | None = None
    dataset_id: str | None = None
    api_key_env: str = "DIFY_API_KEY"
    url: str | None = None
    collection: str | None = None
    text_field: str = "page_content"
    field_map: dict = Field(default_factory=dict)
    required_metadata: list[str] = Field(default_factory=list)


class JudgeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = "ollama"
    model: str = "qwen3:4b"
    base_url: str = "http://localhost:11434"
    max_pairs: int = 100


class Thresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fail_under: int | None = None
    fail_on: str = "critical"
    fail_on_unverified: bool = False


class RuleOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_max_chars: int = 500
    chunk_overlap: int = 50
    stale_max_age_days: int = 365
    near_duplicate_threshold: float = 0.8
    paraphrase_min_similarity: float = 0.55
    min_duplicate_chars: int = 20
    tiny_chunk_chars: int = 30
    huge_chunk_chars: int = 1500
    garbage_ratio_minor: float = 0.02
    garbage_ratio_major: float = 0.10
    boilerplate_min_docs: int = 3
    boilerplate_doc_ratio: float = 0.4


class KblintConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: SourceConfig | None = None
    judge: JudgeConfig | None = None
    thresholds: Thresholds = Field(default_factory=Thresholds)
    rules: RuleOptions = Field(default_factory=RuleOptions)
    max_candidates: int = 200
    disable: list[str] = Field(default_factory=list)
    severity: dict[str, Severity] = Field(default_factory=dict)


def _format_validation_error(exc: ValidationError) -> str:
    """把 pydantic 校验错误整理为带字段路径的中文可读消息。"""
    parts: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ()))
        message = str(error.get("msg", ""))
        parts.append(f"{location}：{message}" if location else message)
    return "；".join(parts)


def load_config(path: Path | None = None) -> KblintConfig:
    """加载配置。

    `path` 为 None 时，若当前工作目录存在 `kblint.yaml` 则读取，否则返回默认配置。
    显式路径不存在或 YAML 非法时抛出 `ConfigError`。
    """
    if path is None:
        candidate = Path.cwd() / DEFAULT_CONFIG_FILENAME
        if not candidate.is_file():
            return KblintConfig()
        path = candidate
    else:
        path = Path(path)
        if not path.is_file():
            raise ConfigError(f"配置文件不存在或不是普通文件：{path}")

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ConfigError(f"配置文件无法解析：{path}：{exc}") from exc

    if raw is None:
        return KblintConfig()
    if not isinstance(raw, dict):
        raise ConfigError(f"配置文件顶层必须是键值映射：{path}")

    try:
        return KblintConfig.model_validate(raw)
    except ValidationError as exc:
        detail = _format_validation_error(exc)
        raise ConfigError(f"配置文件内容无效：{path}：{detail}") from exc
