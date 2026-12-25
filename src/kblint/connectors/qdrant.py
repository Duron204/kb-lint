"""Qdrant REST 只读连接器（``points/scroll``）。

按 ``field_map``（未配置时使用下面的默认别名）把点 payload 映射为
``Document`` / ``Chunk``，并按 ``document_id`` 分组；缺少文本的点会被跳过并计入
``skipped_points``。错误消息只包含状态码或 URL 路径。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from kblint.connectors.base import ConnectorError
from kblint.models import Chunk, Document

_SCROLL_LIMIT = 256

DEFAULT_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "document_id": ("document_id", "doc_id", "document", "source", "file"),
    "title": ("title", "doc_title", "name", "file_name"),
    "source": ("source", "url", "source_path"),
    "date": ("date", "updated_at", "last_updated", "modified", "created_at", "timestamp"),
    "version": ("version",),
    "section": ("section", "heading"),
    "page": ("page", "page_number"),
    "url": ("url",),
}
LIFECYCLE_FIELDS = (
    "expires",
    "valid_until",
    "supersedes",
    "superseded_by",
    "status",
    "review_by",
    "effective",
)
_STRING_FIELDS = ("document_id", "title", "source", "version", "section", "url")
_CHUNK_KNOWN_FIELDS = frozenset(
    {"document_id", "title", "source", "date", "version", "section", "page", "url"}
)
_DOC_METADATA_FIELDS = (
    "title",
    "source",
    "date",
    "version",
    "section",
    "page",
    "url",
    *LIFECYCLE_FIELDS,
)


def _is_present(value: Any) -> bool:
    """None 与空白字符串视为空；0 等非字符串值视为非空。"""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def _pick(payload: dict[str, Any], aliases: tuple[str, ...]) -> Any:
    for alias in aliases:
        if alias in payload:
            value = payload[alias]
            if _is_present(value):
                return value
    return None


def _as_str(value: Any) -> str:
    return value if isinstance(value, str) else str(value)


def _coerce_page(value: Any) -> int | str:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value
    return str(value)


def _coerce_date(value: Any) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=UTC).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        return value
    return str(value)


class QdrantConnector:
    """Qdrant 集合只读连接器：滚动读取所有点并映射为文档。"""

    def __init__(
        self,
        url: str,
        collection: str,
        text_field: str = "page_content",
        field_map: dict[str, Any] | None = None,
        required_metadata: list[str] | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.url = url.rstrip("/")
        self.collection = collection
        self.text_field = text_field
        self.field_map: dict[str, Any] = dict(field_map or {})
        self.required_metadata = list(required_metadata or [])
        self.timeout = timeout
        self.label = f"qdrant:{collection}"
        self.skipped_points = 0

    def fetch(self) -> list[Document]:
        self.skipped_points = 0
        groups: dict[str, list[dict[str, Any]]] = {}
        for point in self._scroll_all():
            payload = point.get("payload")
            if not isinstance(payload, dict):
                self.skipped_points += 1
                continue
            text = payload.get(self.text_field)
            if not isinstance(text, str) or not text.strip():
                self.skipped_points += 1
                continue
            point_id = point.get("id")
            if point_id is None:
                raise ConnectorError("qdrant 返回的点缺少 id")
            fields, lifecycle = self._map_payload(payload)
            doc_key = fields.get("document_id") or str(point_id)
            groups.setdefault(doc_key, []).append(
                {"id": point_id, "text": text, "fields": fields, "lifecycle": lifecycle}
            )
        return [self._build_document(doc_id, entries) for doc_id, entries in groups.items()]

    def _scroll_url(self) -> str:
        collection = quote(self.collection, safe="")
        return f"{self.url}/collections/{collection}/points/scroll"

    def _scroll_all(self) -> list[dict[str, Any]]:
        url = self._scroll_url()
        path = urlsplit(url).path or "/"
        points: list[dict[str, Any]] = []
        offset: Any = None
        seen_offsets: set[Any] = set()
        with httpx.Client(timeout=self.timeout, trust_env=False) as client:
            while True:
                body: dict[str, Any] = {"limit": _SCROLL_LIMIT, "with_payload": True}
                if offset is not None:
                    body["offset"] = offset
                try:
                    response = client.post(url, json=body)
                except httpx.HTTPError as exc:
                    raise ConnectorError(
                        f"qdrant 请求失败：{url}（{type(exc).__name__}）；"
                        "请确认 Qdrant 服务已启动且 --url 正确"
                    ) from exc
                if not response.is_success:
                    raise ConnectorError(
                        f"qdrant 请求失败：{url} 返回 HTTP {response.status_code}；"
                        "请确认 Qdrant 服务地址与集合名正确"
                    )
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise ConnectorError(f"qdrant 返回非法 JSON：{path}") from exc
                result = payload.get("result") if isinstance(payload, dict) else None
                if not isinstance(result, dict):
                    raise ConnectorError(f"qdrant 返回结构非法：{path}（缺少 result 对象）")
                page_points = result.get("points")
                if not isinstance(page_points, list) or not all(
                    isinstance(point, dict) for point in page_points
                ):
                    raise ConnectorError(f"qdrant 返回结构非法：{path}（points 必须是对象列表）")
                points.extend(page_points)
                next_offset = result.get("next_page_offset")
                if next_offset is None:
                    return points
                if not isinstance(next_offset, (int, str)) or isinstance(next_offset, bool):
                    raise ConnectorError(f"qdrant 返回结构非法：{path}（next_page_offset 非法）")
                if next_offset == offset or next_offset in seen_offsets:
                    raise ConnectorError(f"qdrant 分页异常：{path}（next_page_offset 未前进）")
                seen_offsets.add(next_offset)
                offset = next_offset

    def _aliases(self, canonical: str) -> tuple[str, ...]:
        if canonical in self.field_map:
            override = self.field_map[canonical]
            if isinstance(override, str):
                return (override,)
            if isinstance(override, (list, tuple)):
                return tuple(str(alias) for alias in override)
            return (str(override),) if override is not None else ()
        return DEFAULT_FIELD_ALIASES.get(canonical, (canonical,))

    def _map_payload(self, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        fields: dict[str, Any] = {}
        for canonical in _STRING_FIELDS:
            value = _pick(payload, self._aliases(canonical))
            if value is not None:
                fields[canonical] = _as_str(value)

        date_value = _pick(payload, self._aliases("date"))
        if date_value is not None:
            converted = _coerce_date(date_value)
            if converted is not None:
                fields["date"] = converted

        page_value = _pick(payload, self._aliases("page"))
        if page_value is not None:
            fields["page"] = _coerce_page(page_value)

        lifecycle: dict[str, Any] = {}
        for key in LIFECYCLE_FIELDS:
            value = _pick(payload, self._aliases(key))
            if value is not None:
                lifecycle[key] = _as_str(value)

        # 自定义 required_metadata（如 department）按 field_map / 原字段名提取，
        # 供元数据规则在文档级检查。
        for key in self.required_metadata:
            if key in fields or key in lifecycle or key in ("document_id", "text"):
                continue
            value = _pick(payload, self._aliases(key))
            if value is not None:
                fields[key] = _as_str(value)
        return fields, lifecycle

    def _build_document(self, doc_id: str, entries: list[dict[str, Any]]) -> Document:
        chunks: list[Chunk] = []
        for position, entry in enumerate(entries):
            fields = entry["fields"]
            custom_fields = {
                key: value
                for key, value in fields.items()
                if key not in _CHUNK_KNOWN_FIELDS
            }
            chunks.append(
                Chunk(
                    id=str(entry["id"]),
                    document_id=doc_id,
                    text=entry["text"],
                    position=position,
                    title=fields.get("title"),
                    source=fields.get("source"),
                    section=fields.get("section"),
                    page=fields.get("page"),
                    url=fields.get("url"),
                    date=fields.get("date"),
                    version=fields.get("version"),
                    metadata={**entry["lifecycle"], **custom_fields},
                )
            )

        metadata: dict[str, Any] = {}
        for field_name in _DOC_METADATA_FIELDS:
            source_key = "lifecycle" if field_name in LIFECYCLE_FIELDS else "fields"
            for entry in entries:
                value = entry[source_key].get(field_name)
                if _is_present(value):
                    metadata[field_name] = value
                    break
        for field_name in self.required_metadata:
            if field_name in metadata:
                continue
            for entry in entries:
                value = entry["fields"].get(field_name)
                if _is_present(value):
                    metadata[field_name] = value
                    break

        return Document(
            id=doc_id,
            title=metadata.get("title"),
            text="\n".join(chunk.text for chunk in chunks),
            chunks=chunks,
            metadata=metadata,
            available_fields=["document_id", "text", *self.required_metadata],
        )
