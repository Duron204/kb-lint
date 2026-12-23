"""源连接器构建入口：按 `SourceConfig.type` 分发（files / dify / qdrant）。"""

from __future__ import annotations

from kblint.config import RuleOptions, SourceConfig
from kblint.connectors.base import ConnectorError, SourceConnector
from kblint.connectors.dify import DifyConnector
from kblint.connectors.files import FilesConnector
from kblint.connectors.qdrant import QdrantConnector

__all__ = [
    "ConnectorError",
    "DifyConnector",
    "FilesConnector",
    "QdrantConnector",
    "SourceConnector",
    "build_source",
]

DEFAULT_DIFY_BASE_URL = "http://localhost/v1"


def build_source(
    source: SourceConfig, options: RuleOptions, api_key: str | None = None
) -> SourceConnector:
    """根据源配置构造连接器；未知的 `source.type` 抛出 `ConnectorError`。"""
    if source.type == "files":
        return FilesConnector(
            source.path,
            chunk_max_chars=options.chunk_max_chars,
            chunk_overlap=options.chunk_overlap,
        )
    if source.type == "dify":
        if not source.dataset_id:
            raise ConnectorError("dify 源需要 --dataset-id")
        if not api_key:
            raise ConnectorError("dify 源需要 API key（--api-key 或环境变量 DIFY_API_KEY）")
        return DifyConnector(source.base_url or DEFAULT_DIFY_BASE_URL, source.dataset_id, api_key)
    if source.type == "qdrant":
        if not source.url or not source.collection:
            raise ConnectorError("qdrant 源需要 --url 与 --collection")
        return QdrantConnector(
            source.url,
            source.collection,
            text_field=source.text_field,
            field_map=source.field_map,
            required_metadata=source.required_metadata,
        )
    raise ConnectorError(f"不支持的 source.type：{source.type}")
