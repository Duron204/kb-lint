"""元数据完整性确定性规则（文档级，``action="re-ingest"``）。

- ``KB-MET-001`` 缺元数据字段：每篇文档的应查字段 = ``document.available_fields``
  加 ``config.source.required_metadata``（按出现顺序去重）。逐字段判空：
  ``document_id`` 看 ``Document.id``；``text`` 看文档正文或任一文本块是否非空；
  其余 Chunk 属性字段（title、source、section、page、url、date、version）优先看
  各块属性，再用 ``document.metadata`` 兜底（``title`` 还接受 ``Document.title``）；
  未知字段名只看 ``document.metadata``。有缺失字段 → 每篇文档一条 issue，
  ``evidence={"missing": [...]}``。
"""

from __future__ import annotations

from kblint.models import Document, Issue, Severity
from kblint.rules.base import RuleContext, RuleSpec, make_issue

RULE_MISSING_METADATA = "KB-MET-001"

SUGGESTION_MISSING_METADATA = "补充 frontmatter / payload 元数据后重新入库"

_CHUNK_ATTRIBUTE_FIELDS = frozenset(
    {"title", "source", "section", "page", "url", "date", "version"}
)


def _is_empty(value: object) -> bool:
    """None、空字符串与纯空白字符串视为空；其余（如 ``page=0``）视为非空。"""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    return False


def _required_fields(doc: Document, ctx: RuleContext) -> list[str]:
    """应查字段：available_fields + config.source.required_metadata，保序去重。"""
    fields: list[str] = []
    seen: set[str] = set()
    for field in doc.available_fields:
        if field not in seen:
            seen.add(field)
            fields.append(field)
    config = ctx.config
    if config is not None and config.source is not None:
        for field in config.source.required_metadata:
            if field not in seen:
                seen.add(field)
                fields.append(field)
    return fields


def _field_present(doc: Document, field: str) -> bool:
    """判断文档是否具备指定元数据字段。"""
    if field == "document_id":
        return not _is_empty(doc.id)
    if field == "text":
        if not _is_empty(doc.text):
            return True
        return any(not _is_empty(chunk.text) for chunk in doc.chunks)
    if field in _CHUNK_ATTRIBUTE_FIELDS and any(
        not _is_empty(getattr(chunk, field, None)) for chunk in doc.chunks
    ):
        return True
    if not _is_empty(doc.metadata.get(field)):
        return True
    if any(not _is_empty(chunk.metadata.get(field)) for chunk in doc.chunks):
        return True
    return field == "title" and not _is_empty(doc.title)


def rule_missing_metadata(ctx: RuleContext) -> list[Issue]:
    """KB-MET-001：每篇文档缺少的应查元数据字段，合并为一条 issue。"""
    issues: list[Issue] = []
    for doc in ctx.documents:
        required = _required_fields(doc, ctx)
        missing = [field for field in required if not _field_present(doc, field)]
        if not missing:
            continue
        issues.append(
            make_issue(
                ctx,
                RULE_MISSING_METADATA,
                "metadata",
                Severity.MINOR,
                f"缺少元数据字段：{'、'.join(missing)}",
                document_id=doc.id,
                document_title=doc.title,
                suggestion=SUGGESTION_MISSING_METADATA,
                action="re-ingest",
                evidence={"missing": missing},
            )
        )
    return issues


METADATA_RULES: list[RuleSpec] = [
    RuleSpec(RULE_MISSING_METADATA, "metadata", Severity.MINOR, rule_missing_metadata),
]
