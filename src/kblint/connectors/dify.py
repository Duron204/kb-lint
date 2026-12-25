"""Dify 知识库只读连接器（Knowledge Base API）。

接口：
- ``GET {base_url}/datasets/{dataset_id}/documents`` 列出文档（按 ``has_more`` 翻页）；
- ``GET {base_url}/datasets/{dataset_id}/documents/{document_id}/segments`` 列出文档分段。

鉴权头为 ``Authorization: Bearer <api_key>``；任何请求失败、非法 JSON 或畸形响应都转为
``ConnectorError``，错误消息只包含状态码或 URL 路径，绝不包含 API key。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from kblint.connectors.base import ConnectorError
from kblint.models import Chunk, Document

_PAGE_LIMIT = 100


def _to_date_string(value: Any) -> str | None:
    """把 ``updated_at`` 转为 ``YYYY-MM-DD``（UTC）；无法解析或缺失返回 ``None``。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=UTC).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if len(text) >= 10 and text[4] == "-" and text[7] == "-":
            return text[:10]
    return None


class DifyConnector:
    """Dify 知识库只读连接器：把数据集中的文档与分段映射为 ``Document`` / ``Chunk``。"""

    def __init__(
        self, base_url: str, dataset_id: str, api_key: str, timeout: float = 30.0
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.dataset_id = dataset_id
        self.api_key = api_key
        self.timeout = timeout
        self.label = f"dify:{dataset_id}"

    def fetch(self) -> list[Document]:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        with httpx.Client(timeout=self.timeout, headers=headers, trust_env=False) as client:
            documents: list[Document] = []
            for doc_meta in self._paginate(client, self._documents_path()):
                documents.append(self._build_document(client, doc_meta))
            return documents

    def _documents_path(self) -> str:
        return f"/datasets/{quote(self.dataset_id, safe='')}/documents"

    def _segments_path(self, document_id: str) -> str:
        dataset = quote(self.dataset_id, safe="")
        doc = quote(document_id, safe="")
        return f"/datasets/{dataset}/documents/{doc}/segments"

    def _get_page(self, client: httpx.Client, path: str, page: int) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        display_path = urlsplit(url).path or path
        try:
            response = client.get(url, params={"page": page, "limit": _PAGE_LIMIT})
        except httpx.HTTPError as exc:
            raise ConnectorError(
                f"dify 请求失败：{url}（{type(exc).__name__}）；"
                "请确认 Dify 服务已启动且 --base-url 正确"
            ) from exc
        if not response.is_success:
            raise ConnectorError(
                f"dify 请求失败：{url} 返回 HTTP {response.status_code}；"
                "请检查 --base-url、--dataset-id 与 API key"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ConnectorError(f"dify 返回非法 JSON：{display_path}") from exc
        if not isinstance(payload, dict):
            raise ConnectorError(f"dify 返回结构非法：{display_path}（响应不是 JSON 对象）")
        return payload

    def _paginate(self, client: httpx.Client, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            payload = self._get_page(client, path, page)
            data = payload.get("data")
            if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
                raise ConnectorError(f"dify 返回结构非法：{path}（data 必须是对象列表）")
            has_more = payload.get("has_more")
            if not isinstance(has_more, bool):
                raise ConnectorError(f"dify 返回结构非法：{path}（has_more 必须是布尔值）")
            if has_more and not data:
                raise ConnectorError(f"dify 分页异常：{path} 声明 has_more 但 data 为空")
            items.extend(data)
            if not has_more:
                return items
            page += 1

    def _build_document(self, client: httpx.Client, doc_meta: dict[str, Any]) -> Document:
        doc_id = doc_meta.get("id")
        if not isinstance(doc_id, str) or not doc_id:
            raise ConnectorError("dify 文档缺少合法的 id")
        name = doc_meta.get("name")
        title = name if isinstance(name, str) and name.strip() else None
        date = _to_date_string(doc_meta.get("updated_at"))

        chunks: list[Chunk] = []
        for index, segment in enumerate(self._paginate(client, self._segments_path(doc_id))):
            segment_id = segment.get("id")
            content = segment.get("content")
            if not isinstance(segment_id, str) or not segment_id:
                raise ConnectorError(f"dify 分段缺少合法的 id（文档 {doc_id}）")
            if not isinstance(content, str):
                raise ConnectorError(f"dify 分段缺少文本内容（文档 {doc_id}）")
            chunks.append(
                Chunk(
                    id=segment_id,
                    document_id=doc_id,
                    text=content,
                    position=index,
                    title=title,
                    date=_to_date_string(segment.get("updated_at")),
                    source=doc_id,
                )
            )

        metadata: dict[str, Any] = (
            {"date": date, "updated_at": date} if date else {}
        )
        return Document(
            id=doc_id,
            title=title,
            text="\n".join(chunk.text for chunk in chunks),
            chunks=chunks,
            metadata=metadata,
            available_fields=["document_id", "title", "date"],
        )
