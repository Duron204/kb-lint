"""判官 prompt 模板（``PROMPT_VERSION = "v1"``）。

三种任务类型共用同一套输出契约：只输出一个 JSON 对象
``{"verdict": ..., "reason": ..., "suggestion": ...}``，``verdict`` 只能是
``conflict`` / ``consistent`` / ``unclear``。三个取值在不同任务类型下语义不同，
因此系统指令里逐条写明每个 kind 的判定规则，避免模型混淆。
"""

from __future__ import annotations

from typing import Literal

PROMPT_VERSION = "v1"

JudgeKind = Literal["conflict", "stale", "paraphrase"]

_OUTPUT_CONTRACT = (
    '只输出一个 JSON 对象：{"verdict": "conflict|consistent|unclear", '
    '"reason": "≤60字中文", "suggestion": "≤40字中文"}'
)

_KIND_SECTIONS: dict[str, str] = {
    "conflict": (
        "任务类型：矛盾检测（conflict）。\n"
        "判断文本 A 与文本 B 是否就同一事实给出互相矛盾的数字、日期、金额或规定。\n"
        '- verdict = "conflict"：两段就同一事实互相矛盾（数字、日期、金额或规定冲突）。\n'
        '- verdict = "consistent"：两段就同一事实的表述一致，或可以同时成立。\n'
        '- verdict = "unclear"：信息不足，无法判断两段是否针对同一事实或是否矛盾。'
    ),
    "stale": (
        "任务类型：过期取代检测（stale）。文本 A 是旧版本，文本 B 是新版本。\n"
        "判断旧版本文本 A 是否已被新版本文本 B 取代或作废。\n"
        '- verdict = "conflict"：A 已被 B 取代或作废，旧版本内容应清理。\n'
        '- verdict = "consistent"：A 仍有效、未被 B 取代，两段可以并存。\n'
        '- verdict = "unclear"：无法判断 A 是否已被 B 取代。'
    ),
    "paraphrase": (
        "任务类型：换种说法检测（paraphrase）。\n"
        "判断文本 A 与文本 B 是否表达同一信息，只是换了说法。\n"
        '- verdict = "conflict"：两段是同一信息的换种说法（内容冗余重复，应删除其中一段）。\n'
        '- verdict = "consistent"：两段是互补信息（各自提供不同内容，都应保留）。\n'
        '- verdict = "unclear"：无法判断两段是重复还是互补。'
    ),
}

_TEXT_LABELS: dict[str, tuple[str, str]] = {
    "conflict": ("文本 A", "文本 B"),
    "stale": ("文本 A（旧版本）", "文本 B（新版本）"),
    "paraphrase": ("文本 A", "文本 B"),
}

_SYSTEM_INSTRUCTIONS = (
    "你是一个严谨的中文知识库质检判官。你会收到两段来自知识库的原文（文本 A 与文本 B），"
    "请只依据这两段原文本身做判断，不要臆测原文没有给出的信息。\n\n"
    "{kind_section}\n\n"
    "输出要求：\n"
    "1. 只输出一个 JSON 对象，不要输出任何解释、前后缀或 Markdown 代码块。\n"
    '2. JSON 格式固定为：{{"verdict": "conflict|consistent|unclear", '
    '"reason": "≤60字中文", "suggestion": "≤40字中文"}}。\n'
    '3. verdict 只能取 "conflict"、"consistent"、"unclear" 之一，含义以本任务类型的说明为准。\n'
    "4. reason 用不超过 60 字的中文说明判断依据；引用原文中的数字、日期、金额或规定时不得改动原文。\n"
    "5. suggestion 用不超过 40 字的中文给出可执行的清理建议；没有建议时填空字符串。\n"
    "6. 保持确定性（temperature=0）：同样的输入必须给出相同的结论。\n"
    "7. 不得改动、润色或编造原文引用。"
)


def build_messages(kind: JudgeKind, a_text: str, b_text: str) -> list[dict[str, str]]:
    """构造 ``/api/chat`` 的 messages：中文系统指令 + 含两段原文与输出契约的用户消息。

    两段原文原样放入用户消息，用分隔标记 <<<A_START>>>…<<<A_END>>> /
    <<<B_START>>>…<<<B_END>>> 界定，不做任何改写。未知 ``kind`` 抛 ``ValueError``。
    """
    kind_section = _KIND_SECTIONS.get(kind)
    if kind_section is None:
        raise ValueError(f"未知的判官任务类型：{kind!r}（可选：conflict、stale、paraphrase）")
    label_a, label_b = _TEXT_LABELS[kind]
    system = _SYSTEM_INSTRUCTIONS.format(kind_section=kind_section)
    user = (
        f"请按任务类型 {kind} 判断下面两段知识库原文。\n\n"
        f"{label_a}：\n<<<A_START>>>\n{a_text}\n<<<A_END>>>\n\n"
        f"{label_b}：\n<<<B_START>>>\n{b_text}\n<<<B_END>>>\n\n"
        f"{_OUTPUT_CONTRACT}"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
