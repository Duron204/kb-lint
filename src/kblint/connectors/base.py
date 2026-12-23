"""源连接器协议与统一异常。"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from kblint.models import Document


class ConnectorError(Exception):
    """连接器无法读取源、配置不支持或数据格式非法。"""


@runtime_checkable
class SourceConnector(Protocol):
    """知识库源连接器协议：提供人类可读标签与拉取文档的方法。"""

    label: str

    def fetch(self) -> list[Document]: ...
