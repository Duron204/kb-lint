"""判官层公共接口：可用性异常、判定结果模型与 Judge 协议。"""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel

Verdict = Literal["conflict", "consistent", "unclear"]


class JudgeUnavailableError(RuntimeError):
    """本地判官（Ollama）不可用，或所需模型尚未拉取。"""


class JudgeResult(BaseModel):
    """单对文本的判官结论。

    ``verdict`` 只能是 ``conflict`` / ``consistent`` / ``unclear`` 之一，
    具体语义随任务类型（conflict / stale / paraphrase）而定。
    """

    verdict: Verdict
    reason: str = ""
    suggestion: str = ""


@runtime_checkable
class Judge(Protocol):
    """判官协议：OllamaJudge 与测试用假判官都实现它。

    约定：实现若维护缓存命中计数，应暴露 ``cache_hits: int`` 属性
    （从 0 开始，每次缓存命中加 1），流水线用 ``getattr(judge, "cache_hits", 0)`` 读取。
    """

    model: str
    prompt_version: str
    max_pairs: int

    def check_ready(self) -> None: ...

    def review(self, kind: str, a_text: str, b_text: str) -> JudgeResult | None: ...
