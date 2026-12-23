"""规则框架：规则上下文、规则描述、统一构造 Issue 与确定性规则执行器。

新增规则的约定（后续各任务新增规则模块时照此实现）：

1. 每条规则是一个纯函数 ``func(ctx: RuleContext) -> list[Issue]``：按输入顺序遍历
   ``ctx.documents`` / ``ctx.chunks``，不修改任何输入，不做网络/文件 I/O。
   中文写进 ``message`` / ``suggestion``；``rule_id``、``category``、``action`` 用英文。
2. 规则函数不直接实例化 ``Issue``，而是调用 :func:`make_issue`，由它统一补齐文档信息
   与字段默认值。
3. 用 ``RuleSpec(rule_id, category, default_severity, func)`` 描述规则，按顺序放进所在
   模块的注册列表（如 ``duplicate.DUPLICATE_RULES``），再由 ``kblint.rules.ALL_RULES``
   按展示顺序汇总。
4. 不要自己给 ``issue.id`` 赋值：:func:`run_deterministic_rules` 在规则执行完后按
   ``<rule_id>-<序号:03d>`` 统一编号并应用 ``config.severity`` 的严重度覆写。
   规则函数只需给出默认严重度（如 ``Severity.MAJOR``）。

:func:`make_issue` 用法：

- chunk 级问题：传 ``chunk_ids``，不传 ``document_id`` / ``document_title``，自动取
  ``ctx`` 中第一个命中块所属文档的 id 与标题::

      make_issue(
          ctx, "KB-DUP-001", "duplicate", Severity.MAJOR,
          "发现 2 个完全重复的文本块",
          chunk_ids=["a.md#0", "b.md#0"],
          suggestion="保留一份，删除其余重复文本块",
          action="delete",
          evidence={"count": 2},
      )

- 文档级问题：传 ``document_id`` / ``document_title``，不传 ``chunk_ids``::

      make_issue(
          ctx, "KB-STA-001", "stale", Severity.MAJOR,
          "文档已超过有效期",
          document_id=doc.id,
          document_title=doc.title,
          suggestion="更新或下架该文档",
          action="re-ingest",
          evidence={"date": "2024-01-01"},
      )
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date

from kblint.config import KblintConfig, RuleOptions
from kblint.models import Chunk, Document, Issue, Severity, Status


@dataclass
class RuleContext:
    """单次规则运行的只读上下文。

    ``chunks`` 是全部文档的块按文档、位置顺序拍平后的列表；``config`` 可选，
    供需要读取源配置（如 ``config.source.required_metadata``）的规则使用。
    """

    documents: list[Document]
    chunks: list[Chunk]
    options: RuleOptions
    now: date
    config: KblintConfig | None = None
    _chunks_by_id: dict[str, Chunk] = field(init=False, repr=False, compare=False)
    _documents_by_id: dict[str, Document] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._chunks_by_id = {chunk.id: chunk for chunk in self.chunks}
        self._documents_by_id = {doc.id: doc for doc in self.documents}

    def find_chunk(self, chunk_id: str) -> Chunk | None:
        """按 id 查找块。"""
        return self._chunks_by_id.get(chunk_id)

    def find_document(self, document_id: str) -> Document | None:
        """按 id 查找文档。"""
        return self._documents_by_id.get(document_id)


@dataclass(frozen=True)
class RuleSpec:
    """一条确定性规则的注册项。"""

    rule_id: str
    category: str
    default_severity: Severity
    func: Callable[[RuleContext], list[Issue]]


def make_issue(
    ctx: RuleContext,
    rule_id: str,
    category: str,
    severity: Severity,
    message: str,
    *,
    chunk_ids: Sequence[str] = (),
    document_id: str | None = None,
    document_title: str | None = None,
    suggestion: str = "",
    action: str = "",
    evidence: dict | None = None,
    status: Status = Status.CONFIRMED,
) -> Issue:
    """构造 Issue；chunk 级调用会自动从第一个命中块补齐 `document_id` / `document_title`。

    ``document_id`` 已显式给出时不做自动补齐；``evidence`` 省略时为 ``{}``。
    ``id`` 留空，由 :func:`run_deterministic_rules` 统一编号。
    """
    ids = list(chunk_ids)
    if ids and document_id is None:
        for chunk_id in ids:
            chunk = ctx.find_chunk(chunk_id)
            if chunk is None:
                continue
            document_id = chunk.document_id
            if document_title is None:
                document_title = chunk.title
                if document_title is None:
                    doc = ctx.find_document(chunk.document_id)
                    document_title = doc.title if doc is not None else None
            break
    return Issue(
        rule_id=rule_id,
        category=category,
        severity=severity,
        status=status,
        message=message,
        suggestion=suggestion,
        action=action,
        chunk_ids=ids,
        document_id=document_id,
        document_title=document_title,
        evidence=dict(evidence) if evidence else {},
    )


def run_deterministic_rules(
    documents: list[Document],
    options: RuleOptions,
    config: KblintConfig,
    now: date,
) -> list[Issue]:
    """按 ``ALL_RULES`` 顺序运行确定性规则，返回带编号的 issue 列表。

    - 跳过 ``config.disable`` 中的 rule_id；
    - ``config.severity`` 中给出覆写的规则改用覆写后的严重度（str 或 ``Severity``）；
    - 每个规则的 issue 按产出顺序编号为 ``f"{rule_id}-{n:03d}"``（每规则从 1 开始）。
    """
    from kblint.rules import ALL_RULES

    chunks = [chunk for doc in documents for chunk in doc.chunks]
    ctx = RuleContext(
        documents=list(documents),
        chunks=chunks,
        options=options,
        now=now,
        config=config,
    )
    disabled = set(config.disable)
    counters: dict[str, int] = {}
    issues: list[Issue] = []
    for spec in ALL_RULES:
        if spec.rule_id in disabled:
            continue
        for issue in spec.func(ctx):
            override = config.severity.get(issue.rule_id)
            if override is not None:
                issue.severity = Severity(override)
            counters[issue.rule_id] = counters.get(issue.rule_id, 0) + 1
            issue.id = f"{issue.rule_id}-{counters[issue.rule_id]:03d}"
            issues.append(issue)
    return issues
