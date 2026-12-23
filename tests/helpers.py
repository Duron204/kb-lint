"""测试共享辅助：构造 Document / Chunk 的最小工厂。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kblint.models import Chunk, Document

_UNSET: Any = object()
DEFAULT_AVAILABLE_FIELDS = ["document_id", "title", "source"]


def make_doc(
    doc_id: str,
    texts: list[str],
    *,
    title: Any = _UNSET,
    available_fields: list[str] | None = None,
    **kw: Any,
) -> Document:
    """用若干 chunk 文本构造 Document。

    - `title` 未传时默认取 `doc_id` 去掉扩展名；显式传 `title=None` 时保持 None。
    - 其余关键字参数只写入 `Document.metadata`，不会自动补齐 `source` 等字段。
    - Chunk id 约定为 `f"{doc_id}#{i}"`，`position=i`，`Chunk.title` 跟随文档 title。
    """
    if title is _UNSET:
        title = Path(doc_id).stem
    chunks = [
        Chunk(id=f"{doc_id}#{i}", document_id=doc_id, text=text, position=i, title=title)
        for i, text in enumerate(texts)
    ]
    return Document(
        id=doc_id,
        title=title,
        text="\n".join(texts),
        chunks=chunks,
        metadata=dict(kw),
        available_fields=list(DEFAULT_AVAILABLE_FIELDS) if available_fields is None else list(available_fields),
    )
