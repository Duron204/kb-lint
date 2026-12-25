"""判官结果缓存 Cache 的测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kblint.judge import Cache, JudgeResult


def test_default_path_is_kblint_cache_json():
    cache = Cache()
    assert cache.path == Path(".kblint/cache.json")


def test_missing_file_returns_none_and_creates_nothing(tmp_path):
    path = tmp_path / ".kblint" / "cache.json"
    cache = Cache(path)
    assert cache.get("nope") is None
    assert not path.parent.exists()


def test_set_get_and_persist_across_instances(tmp_path):
    path = tmp_path / "cache.json"
    cache = Cache(path)
    result = JudgeResult(verdict="conflict", reason="金额冲突", suggestion="删除旧版")
    cache.set("k1", result)
    assert cache.get("k1") == result

    reloaded = Cache(path)
    assert reloaded.get("k1") == result
    assert reloaded.get("missing") is None


def test_set_creates_parent_dirs(tmp_path):
    path = tmp_path / "a" / "b" / "cache.json"
    cache = Cache(path)
    cache.set("k", JudgeResult(verdict="consistent"))
    assert path.is_file()
    assert Cache(path).get("k") == JudgeResult(verdict="consistent")


def test_file_format_keeps_chinese_readable_and_has_expected_shape(tmp_path):
    path = tmp_path / "cache.json"
    Cache(path).set("k1", JudgeResult(verdict="unclear", reason="证据不足", suggestion="人工复核"))
    raw = path.read_text(encoding="utf-8")
    assert "证据不足" in raw and "人工复核" in raw
    assert "\\u" not in raw
    assert json.loads(raw) == {
        "k1": {"verdict": "unclear", "reason": "证据不足", "suggestion": "人工复核"}
    }


def test_corrupted_json_treated_as_miss(tmp_path):
    path = tmp_path / "cache.json"
    path.write_text("{not valid json", encoding="utf-8")
    cache = Cache(path)
    assert cache.get("k1") is None
    # 仍可写入并覆盖损坏文件
    result = JudgeResult(verdict="conflict", reason="冲突")
    cache.set("k1", result)
    assert Cache(path).get("k1") == result


def test_invalid_entries_ignored(tmp_path):
    path = tmp_path / "cache.json"
    path.write_text(
        json.dumps(
            {
                "good": {"verdict": "conflict", "reason": "冲突", "suggestion": "删"},
                "bad_verdict": {"verdict": "maybe", "reason": "?", "suggestion": ""},
                "missing_verdict": {"reason": "x"},
                "not_dict": "hello",
                "non_str_verdict": {"verdict": 1},
                "null_entry": None,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    cache = Cache(path)
    assert cache.get("good") == JudgeResult(verdict="conflict", reason="冲突", suggestion="删")
    for key in ("bad_verdict", "missing_verdict", "not_dict", "non_str_verdict", "null_entry"):
        assert cache.get(key) is None


def test_non_object_top_level_treated_as_empty(tmp_path):
    path = tmp_path / "cache.json"
    path.write_text('["not", "an", "object"]', encoding="utf-8")
    assert Cache(path).get("k") is None


def test_extra_fields_ignored(tmp_path):
    path = tmp_path / "cache.json"
    path.write_text(
        json.dumps(
            {
                "k": {
                    "verdict": "consistent",
                    "reason": "一致",
                    "suggestion": "",
                    "model": "qwen3:4b",
                    "extra": 1,
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    result = Cache(path).get("k")
    assert result == JudgeResult(verdict="consistent", reason="一致", suggestion="")
    assert result is not None
    assert set(result.model_dump()) == {"verdict", "reason", "suggestion"}


def test_missing_reason_and_suggestion_default_to_empty(tmp_path):
    path = tmp_path / "cache.json"
    path.write_text(json.dumps({"k": {"verdict": "unclear"}}), encoding="utf-8")
    assert Cache(path).get("k") == JudgeResult(verdict="unclear")


def test_set_raises_oserror_when_parent_path_is_a_file(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    cache = Cache(blocker / "cache.json")
    with pytest.raises(OSError):
        cache.set("k", JudgeResult(verdict="consistent"))


def test_set_and_get_redact_pii(tmp_path):
    path = tmp_path / "cache.json"
    cache = Cache(path)
    result = JudgeResult(
        verdict="conflict",
        reason="联系人 13812345678 信息不一致",
        suggestion="发送邮件到 zhangsan@example.com 确认",
    )
    cache.set("k", result)
    raw = path.read_text(encoding="utf-8")
    assert "13812345678" not in raw
    assert "zhangsan@example.com" not in raw
    stored = Cache(path).get("k")
    assert stored == JudgeResult(
        verdict="conflict",
        reason="联系人 138****5678 信息不一致",
        suggestion="发送邮件到 z***@example.com 确认",
    )


def test_load_redacts_preexisting_pii(tmp_path):
    path = tmp_path / "cache.json"
    path.write_text(
        json.dumps(
            {
                "k": {
                    "verdict": "conflict",
                    "reason": "旧缓存里残留 11010519491231002X",
                    "suggestion": "联系 13812345678",
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    result = Cache(path).get("k")
    assert result is not None
    assert "11010519491231002X" not in result.reason
    assert "110***********002X" in result.reason
    assert result.suggestion == "联系 138****5678"
