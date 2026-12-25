"""Ollama 本地判官客户端。

- ``check_ready()``：GET ``{base_url}/api/tags``，确认服务可用且模型已拉取。
- ``review()``：先查缓存；未命中则 POST ``{base_url}/api/chat`` 并要求模型输出 JSON。
  任何失败（网络/超时/HTTP 状态码/响应包不合法/内容无法解析出带字符串 verdict 的
  JSON 对象）都重试 1 次，仍失败返回 ``None`` 且不写缓存。
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import httpx

from kblint.judge import prompts
from kblint.judge.base import JudgeResult, JudgeUnavailableError
from kblint.judge.cache import Cache
from kblint.rules.sensitive import redact_sensitive

_VALID_VERDICTS = frozenset({"conflict", "consistent", "unclear"})
_MAX_ATTEMPTS = 2  # 首次 + 解析/请求失败后重试 1 次
_JSON_OBJECT_RE = re.compile(r"\{.*\}", re.DOTALL)


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _extract_json_object(content: str) -> dict[str, Any] | None:
    """从模型输出里提取一个 JSON 对象，容忍 Markdown 代码块与前后解释文字。"""
    try:
        data = json.loads(content)
    except ValueError:
        match = _JSON_OBJECT_RE.search(content)
        if match is None:
            return None
        try:
            data = json.loads(match.group(0))
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def _parse_content(content: str) -> JudgeResult | None:
    """解析模型输出的 content；无法得到合法结构返回 None（触发重试）。"""
    data = _extract_json_object(content)
    if data is None:
        return None
    raw_verdict = data.get("verdict")
    if not isinstance(raw_verdict, str):
        return None
    verdict = raw_verdict.strip().lower()
    if verdict not in _VALID_VERDICTS:
        verdict = "unclear"
    return JudgeResult(
        verdict=verdict,
        reason=_as_text(data.get("reason")),
        suggestion=_as_text(data.get("suggestion")),
    )


class OllamaJudge:
    """通过本地 Ollama 服务审核候选文本对。"""

    def __init__(
        self,
        model: str = "qwen3:4b",
        base_url: str = "http://localhost:11434",
        timeout: float = 60.0,
        max_pairs: int = 100,
        cache: Cache | None = None,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_pairs = max_pairs
        self.prompt_version = prompts.PROMPT_VERSION
        self.cache_hits = 0
        self.cache = cache if cache is not None else Cache()

    def check_ready(self) -> None:
        """确认 Ollama 可访问且已拉取所需模型；否则抛出 JudgeUnavailableError。"""
        url = f"{self.base_url}/api/tags"
        try:
            with httpx.Client(timeout=self.timeout, trust_env=False) as client:
                response = client.get(url)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise JudgeUnavailableError(
                f"无法连接本地 Ollama 服务（{self.base_url}），请确认 Ollama 已启动：{exc}"
            ) from exc
        if response.status_code != 200:
            raise JudgeUnavailableError(
                f"本地 Ollama 服务返回状态码 {response.status_code}（{self.base_url}），"
                "无法获取模型列表；请检查 Ollama 服务是否正常。"
            )
        try:
            payload = response.json()
            models = payload["models"]
            names = [
                item["name"]
                for item in models
                if isinstance(item, dict) and isinstance(item.get("name"), str)
            ]
        except (ValueError, KeyError, TypeError) as exc:
            raise JudgeUnavailableError(
                f"本地 Ollama 服务返回的模型列表格式无法解析（{self.base_url}）。"
            ) from exc
        if not any(name.startswith(self.model) for name in names):
            raise JudgeUnavailableError(
                f"Ollama 中未找到模型 {self.model}，请先执行: ollama pull {self.model}"
            )

    def _cache_key(self, kind: str, a_text: str, b_text: str) -> str:
        raw = "|".join(
            [self.model, self.prompt_version, kind, _sha256_hex(a_text), _sha256_hex(b_text)]
        )
        return _sha256_hex(raw)

    def review(self, kind: str, a_text: str, b_text: str) -> JudgeResult | None:
        """审核一对文本：命中缓存直接返回；未命中调用模型，失败重试 1 次后返回 None。"""
        key = self._cache_key(kind, a_text, b_text)
        cached = self.cache.get(key)
        if cached is not None:
            self.cache_hits += 1
            return cached

        body = {
            "model": self.model,
            "messages": prompts.build_messages(kind, a_text, b_text),
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
        }
        for _ in range(_MAX_ATTEMPTS):
            result = self._request_chat(body)
            if result is not None:
                sanitized = result.model_copy(
                    update={
                        "reason": redact_sensitive(result.reason),
                        "suggestion": redact_sensitive(result.suggestion),
                    }
                )
                try:
                    self.cache.set(key, sanitized)
                except OSError:
                    # 缓存只是优化：磁盘不可写不应让整次体检失败
                    pass
                return sanitized
        return None

    def _request_chat(self, body: dict[str, Any]) -> JudgeResult | None:
        """发送一次 /api/chat 请求并解析；任何错误或解析失败都返回 None。"""
        url = f"{self.base_url}/api/chat"
        try:
            with httpx.Client(timeout=self.timeout, trust_env=False) as client:
                response = client.post(url, json=body)
        except (httpx.HTTPError, httpx.InvalidURL):
            return None
        if response.status_code != 200:
            return None
        try:
            content = response.json()["message"]["content"]
        except (ValueError, KeyError, TypeError):
            return None
        if not isinstance(content, str):
            return None
        return _parse_content(content)
