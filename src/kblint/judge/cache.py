"""判官结果缓存：一个 JSON 文件，键为 sha256，值为判定结果。

- 文件不存在 → 空缓存（不会主动创建文件或目录，``set`` 时才创建）。
- 文件损坏、顶层不是对象、单条记录无效 → 按缓存未命中处理，绝不抛异常。
- 写入时保留中文可读（``ensure_ascii=False, indent=2``），先写临时文件再原子替换。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import ValidationError

from kblint.judge.base import JudgeResult
from kblint.rules.sensitive import redact_sensitive

DEFAULT_CACHE_PATH = Path(".kblint/cache.json")
_RESULT_FIELDS = ("verdict", "reason", "suggestion")


def _sanitize_result(result: JudgeResult) -> JudgeResult:
    """判官理由 / 建议写入缓存与返回前统一脱敏，避免原文中的 PII 落盘。"""
    return result.model_copy(
        update={
            "reason": redact_sensitive(result.reason),
            "suggestion": redact_sensitive(result.suggestion),
        }
    )


def _parse_entry(value: dict) -> JudgeResult | None:
    """把单条缓存记录转成 JudgeResult；缺少或非法 verdict 视为无效条目。"""
    fields = {name: value.get(name, "") for name in _RESULT_FIELDS}
    try:
        return _sanitize_result(JudgeResult.model_validate(fields))
    except ValidationError:
        return None


class Cache:
    """以文件为后端的判官结果缓存（首次访问时惰性加载）。"""

    def __init__(self, path: Path = DEFAULT_CACHE_PATH) -> None:
        self.path = Path(path)
        self._entries: dict[str, JudgeResult] | None = None

    def _load(self) -> dict[str, JudgeResult]:
        if self._entries is not None:
            return self._entries
        entries: dict[str, JudgeResult] = {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        if isinstance(raw, dict):
            for key, value in raw.items():
                if not isinstance(key, str) or not isinstance(value, dict):
                    continue
                result = _parse_entry(value)
                if result is not None:
                    entries[key] = result
        self._entries = entries
        return entries

    def get(self, key: str) -> JudgeResult | None:
        """取缓存结果；未命中返回 None。"""
        return self._load().get(key)

    def set(self, key: str, result: JudgeResult) -> None:
        """写入一条结果并持久化到磁盘（reason/suggestion 中的敏感值会先脱敏）。"""
        entries = self._load()
        entries[key] = _sanitize_result(result)
        payload = {k: v.model_dump() for k, v in entries.items()}
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_name(self.path.name + ".tmp")
        try:
            tmp_path.write_text(text, encoding="utf-8")
            os.replace(tmp_path, self.path)
        except OSError:
            tmp_path.unlink(missing_ok=True)
            raise
