"""OllamaJudge 与判官 prompt 的测试（respx 打桩，不访问真实网络）。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest
import respx

from kblint.judge import (
    PROMPT_VERSION,
    Cache,
    Judge,
    JudgeResult,
    JudgeUnavailableError,
    OllamaJudge,
)
from kblint.judge.prompts import build_messages

BASE = "http://localhost:11434"
TAGS_URL = f"{BASE}/api/tags"
CHAT_URL = f"{BASE}/api/chat"

STALE_RESULT = JudgeResult(verdict="conflict", reason="800 与 1500 冲突", suggestion="删除旧版")


def make_judge(tmp_path, **kwargs) -> OllamaJudge:
    """构造判官并显式注入临时缓存，避免触碰 cwd 下的 .kblint/cache.json。"""
    kwargs.setdefault("cache", Cache(tmp_path / "cache.json"))
    return OllamaJudge(**kwargs)


def chat_ok(content: str) -> httpx.Response:
    return httpx.Response(200, json={"message": {"content": content}})


def json_content(**fields) -> str:
    return json.dumps(fields, ensure_ascii=False)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 构造与属性
# ---------------------------------------------------------------------------


def test_init_defaults_and_attributes(tmp_path):
    judge = make_judge(tmp_path, model="qwen3:8b", base_url=BASE + "/", max_pairs=7)
    assert judge.model == "qwen3:8b"
    assert judge.base_url == BASE
    assert judge.timeout == 60.0
    assert judge.max_pairs == 7
    assert judge.prompt_version == PROMPT_VERSION == "v1"
    assert judge.cache_hits == 0
    assert isinstance(judge, Judge)


def test_init_default_parameters(tmp_path):
    judge = OllamaJudge(cache=Cache(tmp_path / "cache.json"))
    assert judge.model == "qwen3:4b"
    assert judge.base_url == BASE
    assert judge.timeout == 60.0
    assert judge.max_pairs == 100


def test_default_cache_is_lazy_and_does_not_touch_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    judge = OllamaJudge()
    assert isinstance(judge.cache, Cache)
    assert judge.cache.path == Path(".kblint/cache.json")
    assert not (tmp_path / ".kblint").exists()


# ---------------------------------------------------------------------------
# check_ready
# ---------------------------------------------------------------------------


def test_check_ready_ok_and_missing_model(tmp_path):
    judge = make_judge(tmp_path)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(TAGS_URL).mock(
            return_value=httpx.Response(200, json={"models": [{"name": "qwen3:4b"}]})
        )
        judge.check_ready()  # 不抛异常

    with respx.mock(assert_all_called=False) as mock:
        mock.get(TAGS_URL).mock(return_value=httpx.Response(200, json={"models": []}))
        with pytest.raises(JudgeUnavailableError) as exc_info:
            judge.check_ready()
    message = str(exc_info.value)
    assert "ollama pull" in message
    assert "ollama pull qwen3:4b" in message


def test_check_ready_prefix_match(tmp_path):
    judge = make_judge(tmp_path, model="qwen3:4b")
    with respx.mock(assert_all_called=False) as mock:
        mock.get(TAGS_URL).mock(
            return_value=httpx.Response(
                200,
                json={"models": [{"name": "llama3:8b"}, {"name": "qwen3:4b-instruct"}]},
            )
        )
        judge.check_ready()


def test_check_ready_non_200_raises(tmp_path):
    judge = make_judge(tmp_path)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(TAGS_URL).mock(return_value=httpx.Response(500, text="boom"))
        with pytest.raises(JudgeUnavailableError) as exc_info:
            judge.check_ready()
    assert "500" in str(exc_info.value)


@pytest.mark.parametrize(
    "exc",
    [httpx.ConnectError("connection refused"), httpx.ReadTimeout("timed out")],
)
def test_check_ready_transport_error_raises(tmp_path, exc):
    judge = make_judge(tmp_path)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(TAGS_URL).mock(side_effect=exc)
        with pytest.raises(JudgeUnavailableError) as exc_info:
            judge.check_ready()
    assert "Ollama" in str(exc_info.value)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"unexpected": True}),
        httpx.Response(200, json={"models": "not-a-list"}),
        httpx.Response(200, text="not json"),
    ],
)
def test_check_ready_malformed_body_raises(tmp_path, response):
    judge = make_judge(tmp_path)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(TAGS_URL).mock(return_value=response)
        with pytest.raises(JudgeUnavailableError):
            judge.check_ready()


# ---------------------------------------------------------------------------
# review：正常解析、请求体、缓存
# ---------------------------------------------------------------------------


def test_review_parses_json_and_caches(tmp_path):
    judge = make_judge(tmp_path)
    content = json_content(verdict="conflict", reason="800 与 1500 冲突", suggestion="删除旧版")
    a_text = "课程费用为 800 元"
    b_text = "课程费用为 1500 元"
    with respx.mock(assert_all_called=False) as mock:
        chat = mock.post(CHAT_URL).mock(
            return_value=httpx.Response(200, json={"message": {"content": content}})
        )
        first = judge.review("conflict", a_text, b_text)
        assert first == STALE_RESULT
        assert judge.cache_hits == 0

        second = judge.review("conflict", a_text, b_text)
        assert second == first
        assert chat.call_count == 1
        assert judge.cache_hits == 1

        body = json.loads(chat.calls[0].request.content)
        assert body == {
            "model": "qwen3:4b",
            "messages": build_messages("conflict", a_text, b_text),
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
        }
    assert (tmp_path / "cache.json").is_file()


def test_review_handles_fenced_json_and_garbage(tmp_path):
    judge = make_judge(tmp_path)
    fenced = '```json\n{"verdict": "conflict", "reason": "旧版已作废", "suggestion": "删除旧版"}\n```'
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=chat_ok(fenced))
        result = judge.review("stale", "旧版 800", "新版 1500")
    assert result == JudgeResult(verdict="conflict", reason="旧版已作废", suggestion="删除旧版")
    assert route.call_count == 1

    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=chat_ok("我不知道"))
        result = judge.review("conflict", "甲", "乙")
    assert result is None
    assert route.call_count == 2


def test_review_bad_verdict_becomes_unclear(tmp_path):
    judge = make_judge(tmp_path)
    content = json_content(verdict="maybe", reason="拿不准", suggestion="")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        result = judge.review("paraphrase", "甲", "乙")
    assert result == JudgeResult(verdict="unclear", reason="拿不准", suggestion="")
    assert route.call_count == 1


@pytest.mark.parametrize("kind", ["conflict", "stale", "paraphrase"])
def test_review_supports_all_kinds(tmp_path, kind):
    judge = make_judge(tmp_path)
    content = json_content(verdict="consistent", reason="可以并存", suggestion="")
    with respx.mock(assert_all_called=False) as mock:
        chat = mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        result = judge.review(kind, "甲", "乙")
    assert result == JudgeResult(verdict="consistent", reason="可以并存", suggestion="")
    body = json.loads(chat.calls[0].request.content)
    assert body["messages"] == build_messages(kind, "甲", "乙")


def test_review_normalizes_verdict_case_and_whitespace(tmp_path):
    judge = make_judge(tmp_path)
    content = json_content(verdict="  Consistent ", reason="一致", suggestion="")
    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        result = judge.review("conflict", "甲", "乙")
    assert result == JudgeResult(verdict="consistent", reason="一致", suggestion="")


def test_review_parses_json_wrapped_in_explanation(tmp_path):
    judge = make_judge(tmp_path)
    content = '分析如下：{"verdict": "consistent", "reason": "数字一致", "suggestion": ""} 以上。'
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        result = judge.review("conflict", "甲", "乙")
    assert result == JudgeResult(verdict="consistent", reason="数字一致", suggestion="")
    assert route.call_count == 1


def test_review_coerces_reason_and_suggestion(tmp_path):
    judge = make_judge(tmp_path)
    content = '{"verdict": "conflict", "reason": 123, "suggestion": null}'
    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        result = judge.review("conflict", "甲", "乙")
    assert result == JudgeResult(verdict="conflict", reason="123", suggestion="")


def test_review_missing_reason_and_suggestion_become_empty(tmp_path):
    judge = make_judge(tmp_path)
    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(return_value=chat_ok('{"verdict": "unclear"}'))
        result = judge.review("conflict", "甲", "乙")
    assert result == JudgeResult(verdict="unclear", reason="", suggestion="")


def test_review_redacts_pii_in_returned_result_and_cache(tmp_path):
    judge = make_judge(tmp_path)
    content = json_content(
        verdict="conflict",
        reason="联系人 13812345678 与旧版不同",
        suggestion="联系 zhangsan@example.com 确认",
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        result = judge.review("conflict", "甲", "乙")
    assert result == JudgeResult(
        verdict="conflict",
        reason="联系人 138****5678 与旧版不同",
        suggestion="联系 z***@example.com 确认",
    )
    raw = (tmp_path / "cache.json").read_text(encoding="utf-8")
    assert "13812345678" not in raw
    assert "zhangsan@example.com" not in raw


# ---------------------------------------------------------------------------
# review：解析失败 → 重试 1 次 → None，失败不写缓存
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [
        json_content(reason="缺少 verdict"),
        '{"verdict": 1}',
        '{"verdict": null}',
        "[1, 2]",
        "42",
        "我不知道",
    ],
)
def test_review_invalid_content_retries_once_then_none(tmp_path, content):
    judge = make_judge(tmp_path)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        result = judge.review("conflict", "甲", "乙")
    assert result is None
    assert route.call_count == 2
    assert judge.cache_hits == 0
    assert not (tmp_path / "cache.json").exists()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="server error"),
        httpx.Response(404, text="model not found"),
        httpx.Response(200, json={"error": "model not found"}),
        httpx.Response(200, json={"message": {"content": 123}}),
        httpx.Response(200, text="not json at all"),
    ],
)
def test_review_bad_envelope_or_http_error_retries_then_none(tmp_path, response):
    judge = make_judge(tmp_path)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=response)
        result = judge.review("conflict", "甲", "乙")
    assert result is None
    assert route.call_count == 2
    assert not (tmp_path / "cache.json").exists()


@pytest.mark.parametrize(
    "exc",
    [httpx.ConnectError("connection refused"), httpx.ReadTimeout("timed out")],
)
def test_review_transport_error_retries_then_none(tmp_path, exc):
    judge = make_judge(tmp_path)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=[exc, exc])
        result = judge.review("conflict", "甲", "乙")
    assert result is None
    assert route.call_count == 2
    assert not (tmp_path / "cache.json").exists()


def test_review_retries_http_500_then_succeeds_and_caches(tmp_path):
    judge = make_judge(tmp_path)
    ok = chat_ok(json_content(verdict="conflict", reason="矛盾", suggestion="删旧"))
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=[httpx.Response(500, text="oops"), ok])
        result = judge.review("conflict", "甲", "乙")
    assert result == JudgeResult(verdict="conflict", reason="矛盾", suggestion="删旧")
    assert route.call_count == 2

    # 成功结果已写入缓存：再次调用不再发 HTTP
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=ok)
        assert judge.review("conflict", "甲", "乙") == result
    assert route.call_count == 0
    assert judge.cache_hits == 1


def test_review_retries_garbage_then_succeeds(tmp_path):
    judge = make_judge(tmp_path)
    ok = chat_ok(json_content(verdict="consistent", reason="一致", suggestion=""))
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=[chat_ok("我不知道"), ok])
        result = judge.review("paraphrase", "甲", "乙")
    assert result == JudgeResult(verdict="consistent", reason="一致", suggestion="")
    assert route.call_count == 2


def test_review_unwritable_cache_is_non_fatal(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    judge = OllamaJudge(cache=Cache(blocker / "cache.json"))
    content = json_content(verdict="conflict", reason="矛盾", suggestion="删旧")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        result = judge.review("conflict", "甲", "乙")
    assert result == JudgeResult(verdict="conflict", reason="矛盾", suggestion="删旧")
    assert route.call_count == 1
    assert judge.cache_hits == 0


def test_failed_review_is_not_cached(tmp_path):
    judge = make_judge(tmp_path)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=chat_ok("我不知道"))
        assert judge.review("conflict", "甲", "乙") is None
        assert judge.review("conflict", "甲", "乙") is None
    assert route.call_count == 4
    assert judge.cache_hits == 0
    assert not (tmp_path / "cache.json").exists()


# ---------------------------------------------------------------------------
# review：缓存跨实例持久化与 key 组成
# ---------------------------------------------------------------------------


def test_cache_persists_across_judge_instances(tmp_path):
    cache_path = tmp_path / "cache.json"
    content = json_content(verdict="conflict", reason="金额冲突", suggestion="删除旧版")
    first = OllamaJudge(cache=Cache(cache_path))
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        r1 = first.review("conflict", "甲", "乙")
    assert route.call_count == 1
    assert r1 is not None

    second = OllamaJudge(cache=Cache(cache_path))
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        r2 = second.review("conflict", "甲", "乙")
    assert route.call_count == 0
    assert r2 == r1
    assert second.cache_hits == 1
    assert first.cache_hits == 0


def test_cache_key_matches_documented_formula(tmp_path):
    cache_path = tmp_path / "cache.json"
    judge = OllamaJudge(cache=Cache(cache_path))
    content = json_content(verdict="conflict", reason="冲突", suggestion="删")
    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        assert judge.review("conflict", "甲", "乙") is not None
    expected_raw = f"qwen3:4b|v1|conflict|{sha256_hex('甲')}|{sha256_hex('乙')}"
    expected_key = sha256_hex(expected_raw)
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    assert list(data) == [expected_key]
    assert data[expected_key] == {"verdict": "conflict", "reason": "冲突", "suggestion": "删"}


def test_cache_key_separates_model_prompt_version_kind_and_texts(tmp_path):
    cache_path = tmp_path / "cache.json"
    content = json_content(verdict="conflict", reason="冲突", suggestion="删")
    seed = OllamaJudge(model="qwen3:4b", cache=Cache(cache_path))
    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(return_value=chat_ok(content))
        assert seed.review("conflict", "甲", "乙") is not None

    other_model = OllamaJudge(model="qwen3:8b", cache=Cache(cache_path))
    other_prompt = OllamaJudge(model="qwen3:4b", cache=Cache(cache_path))
    other_prompt.prompt_version = "v2"
    other_kind = OllamaJudge(model="qwen3:4b", cache=Cache(cache_path))
    other_a = OllamaJudge(model="qwen3:4b", cache=Cache(cache_path))
    other_b = OllamaJudge(model="qwen3:4b", cache=Cache(cache_path))
    cases = [
        (other_model, "conflict", "甲", "乙"),
        (other_prompt, "conflict", "甲", "乙"),
        (other_kind, "stale", "甲", "乙"),
        (other_a, "conflict", "丙", "乙"),
        (other_b, "conflict", "甲", "丁"),
    ]
    for judge, kind, a_text, b_text in cases:
        with respx.mock(assert_all_called=False) as mock:
            route = mock.post(CHAT_URL).mock(return_value=chat_ok(content))
            assert judge.review(kind, a_text, b_text) is not None
        assert route.call_count == 1, (judge.model, judge.prompt_version, kind, a_text, b_text)
        assert judge.cache_hits == 0


# ---------------------------------------------------------------------------
# prompts
# ---------------------------------------------------------------------------


def test_prompt_version_is_v1():
    assert PROMPT_VERSION == "v1"


@pytest.mark.parametrize(
    ("kind", "keywords"),
    [
        ("conflict", ["矛盾", "数字", "日期", "金额", "规定", "一致", "无法判断"]),
        ("stale", ["旧版本", "新版本", "取代", "仍有效", "无法判断"]),
        ("paraphrase", ["换种说法", "冗余", "互补", "无法判断"]),
    ],
)
def test_build_messages_contains_kind_semantics_and_texts(kind, keywords):
    a_text = "第一段原文：学费 800 元"
    b_text = "第二段原文：学费 1500 元"
    messages = build_messages(kind, a_text, b_text)
    assert [m["role"] for m in messages] == ["system", "user"]
    system = messages[0]["content"]
    user = messages[1]["content"]
    assert a_text in user and b_text in user
    assert a_text not in system and b_text not in system
    for keyword in keywords:
        assert keyword in system, keyword
    # 输出契约同时出现在 system 与 user 消息中
    for text in (system, user):
        assert "verdict" in text
        assert "reason" in text
        assert "suggestion" in text
        assert "conflict|consistent|unclear" in text
        assert "≤60字" in text
        assert "≤40字" in text
    # 只输出 JSON、确定性（temperature 0）、不得改动原文
    assert "只输出一个 JSON 对象" in system
    assert "temperature=0" in system
    assert "确定性" in system
    assert "不得改动" in system


def test_build_messages_preserves_text_verbatim_including_special_chars():
    a_text = '第一段\n含 "引号" 和 {"json": 1} 以及 ```代码```'
    b_text = "第二段\t纯文本  <tag>"
    messages = build_messages("conflict", a_text, b_text)
    user = messages[1]["content"]
    assert a_text in user
    assert b_text in user
    assert user.count(a_text) == 1
    assert user.count(b_text) == 1


def test_build_messages_rejects_unknown_kind():
    with pytest.raises(ValueError):
        build_messages("bogus", "甲", "乙")  # type: ignore[arg-type]
