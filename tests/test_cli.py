"""kblint CLI（version / init / check）与退出码的测试。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from kblint.cli import app
from kblint.config import load_config

runner = CliRunner()

CLEAN_BODY = (
    "# 报销制度\n\n"
    "本制度适用于公司全体员工的日常差旅报销，员工应在出差结束后十个工作日内提交申请，"
    "并附上相关票据。"
)
DUP_BODY = "# 住宿标准\n\n住宿标准：一线城市 800 元/晚，二线城市 600 元/晚，凭发票报销。"
CONFLICT_A_BODY = (
    "# 差旅制度甲\n\n"
    "住宿报销上限 800 元/晚。本条款适用于研发部门员工在成都本地出差期间的酒店费用报销。"
)
CONFLICT_B_BODY = (
    "# 差旅制度乙\n\n"
    "住宿报销上限 1500 元/晚。本办法由财务处负责解释，自发布之日起在华东区域各分支机构施行。"
)


def _write_doc(directory: Path, name: str, source: str, body: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    text = f"---\nsource: {source}\n---\n\n{body}\n"
    (directory / name).write_text(text, encoding="utf-8")


def _check_args(source_dir: Path, out_dir: Path, *extra: str) -> list[str]:
    return [
        "check",
        "--source",
        str(source_dir),
        "--out",
        str(out_dir / "kblint-report.html"),
        "--json",
        str(out_dir / "report.json"),
        "--fix-queue",
        str(out_dir / "fix-queue.md"),
        *extra,
    ]


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _combined(result) -> str:
    return result.output + (result.stderr or "")


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _plain(text: str) -> str:
    """去掉 ANSI 样式码：GitHub Actions 等环境会强制着色，rich 会在选项名中间插入转义序列。"""
    return _ANSI_RE.sub("", text)


def test_version_and_init(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.output.strip() == "kblint 0.2.0"

    config_path = tmp_path / "configs" / "kblint.yaml"
    result = runner.invoke(app, ["init", "--path", str(config_path)])
    assert result.exit_code == 0
    assert config_path.is_file()
    config = load_config(config_path)
    assert config.source is not None and config.source.type == "files"
    assert config.judge is None

    result = runner.invoke(app, ["init"])
    assert result.exit_code == 0
    assert (tmp_path / "kblint.yaml").is_file()

    help_result = runner.invoke(app, ["check", "--help"])
    assert help_result.exit_code == 0
    help_text = _plain(help_result.output)
    assert "--fail-on-unverified" in help_text
    assert "--judge-max-pairs" in help_text


def test_check_clean_dir_exits_0_and_writes_outputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)
    out_dir = tmp_path / "out"
    sarif = out_dir / "report.sarif"

    result = runner.invoke(
        app,
        _check_args(src, out_dir, "--no-judge", "--sarif", str(sarif)),
    )
    assert result.exit_code == 0, _combined(result)

    html_path = out_dir / "kblint-report.html"
    json_path = out_dir / "report.json"
    fix_queue_path = out_dir / "fix-queue.md"
    for path in (html_path, json_path, fix_queue_path, sarif):
        assert path.is_file()

    data = _read_json(json_path)
    assert data["score"] == 100
    assert data["source_label"] == f"files:{src}"
    assert html_path.read_text(encoding="utf-8").strip()
    assert fix_queue_path.read_text(encoding="utf-8").strip()

    sarif_data = _read_json(sarif)
    assert sarif_data["version"] == "2.1.0"
    assert sarif_data["runs"][0]["results"] == []

    summary = result.stdout
    assert "100" in summary
    assert str(json_path) in summary
    assert str(html_path) in summary


def test_fail_under_exit_1(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "a.md", "handbook", DUP_BODY)
    _write_doc(src, "b.md", "handbook", DUP_BODY)
    out_dir = tmp_path / "out"

    result = runner.invoke(
        app,
        _check_args(src, out_dir, "--no-judge", "--fail-under", "90"),
    )
    assert result.exit_code == 1
    data = _read_json(out_dir / "report.json")
    assert data["score"] < 90
    combined = _combined(result)
    assert "门禁未通过" in combined
    assert "fail_under=90" in combined


def test_unverified_not_failing_by_default_but_fails_with_flag(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "a.md", "travel-a", CONFLICT_A_BODY)
    _write_doc(src, "b.md", "travel-b", CONFLICT_B_BODY)
    out_dir = tmp_path / "out"

    result = runner.invoke(app, _check_args(src, out_dir, "--no-judge"))
    assert result.exit_code == 0, _combined(result)
    data = _read_json(out_dir / "report.json")
    assert data["stats"]["unverified"] == 1
    assert data["stats"]["confirmed"] == 0

    result = runner.invoke(
        app,
        _check_args(src, out_dir, "--no-judge", "--fail-on-unverified"),
    )
    assert result.exit_code == 1
    combined = _combined(result)
    assert "门禁未通过" in combined
    assert "1 个待复核" in combined


def test_judge_unreachable_exit_2_without_leaking_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app,
        [
            "check",
            "--source",
            "dify",
            "--base-url",
            "http://127.0.0.1:9",
            "--dataset-id",
            "x",
            "--api-key",
            "s3cret-key",
            "--judge",
            "ollama:qwen3:4b",
            "--judge-base-url",
            "http://127.0.0.1:9",
        ],
    )
    assert result.exit_code == 2
    combined = _combined(result)
    assert "错误" in combined
    assert "s3cret-key" not in combined


def test_empty_dir_scores_100_but_gate_fails_by_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "empty"
    src.mkdir()
    out_dir = tmp_path / "out"

    result = runner.invoke(app, _check_args(src, out_dir, "--no-judge"))
    assert result.exit_code == 1, _combined(result)
    data = _read_json(out_dir / "report.json")
    assert data["score"] == 100
    assert data["stats"]["documents"] == 0
    assert data["gate_passed"] is False
    assert any("未发现任何文档" in reason for reason in data["gate_reasons"])
    combined = _combined(result)
    assert "未发现任何文档" in combined
    assert "门禁未通过" in combined
    html = (out_dir / "kblint-report.html").read_text(encoding="utf-8")
    assert "门禁结论：未通过" in html
    assert "空知识库" in html
    fix_queue = (out_dir / "fix-queue.md").read_text(encoding="utf-8")
    assert "> 门禁：未通过" in fix_queue
    assert "空知识库" in fix_queue

    allowed = runner.invoke(
        app, _check_args(src, out_dir, "--no-judge", "--allow-empty")
    )
    assert allowed.exit_code == 0, _combined(allowed)
    allowed_data = _read_json(out_dir / "report.json")
    assert allowed_data["gate_passed"] is True
    assert allowed_data["gate_reasons"] == []


def test_init_refuses_to_overwrite_existing_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "kblint.yaml"
    original = "# 原有内容\nmax_candidates: 7\n"
    target.write_text(original, encoding="utf-8")

    result = runner.invoke(app, ["init", "--path", str(target)])
    assert result.exit_code == 1
    assert target.read_text(encoding="utf-8") == original
    assert "已存在" in _combined(result)


@pytest.mark.parametrize("bad_judge", ["bogus", "ollama:"])
def test_invalid_judge_value_exits_2(tmp_path, monkeypatch, bad_judge):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)
    out_dir = tmp_path / "out"

    result = runner.invoke(app, _check_args(src, out_dir, "--judge", bad_judge))
    assert result.exit_code == 2
    assert "错误" in _combined(result)
    assert not (out_dir / "report.json").exists()


def test_judge_none_runs_deterministic_mode(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "a.md", "travel-a", CONFLICT_A_BODY)
    _write_doc(src, "b.md", "travel-b", CONFLICT_B_BODY)
    out_dir = tmp_path / "out"

    result = runner.invoke(app, _check_args(src, out_dir, "--judge", "none"))
    assert result.exit_code == 0, _combined(result)
    data = _read_json(out_dir / "report.json")
    assert data["judge_meta"]["enabled"] is False
    assert data["stats"]["unverified"] == 1
    assert not (tmp_path / ".kblint").exists()


def test_config_driven_judge_unreachable_and_no_judge_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)
    out_dir = tmp_path / "out"
    (tmp_path / "kblint.yaml").write_text(
        "judge:\n"
        "  provider: ollama\n"
        "  model: qwen3:4b\n"
        "  base_url: http://127.0.0.1:9\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, _check_args(src, out_dir))
    assert result.exit_code == 2
    assert "错误" in _combined(result)

    result = runner.invoke(app, _check_args(src, out_dir, "--no-judge"))
    assert result.exit_code == 0, _combined(result)
    data = _read_json(out_dir / "report.json")
    assert data["judge_meta"]["enabled"] is False


def test_fail_on_from_config_and_cli_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "a.md", "handbook", DUP_BODY)
    _write_doc(src, "b.md", "handbook", DUP_BODY)
    out_dir = tmp_path / "out"
    config_path = tmp_path / "custom.yaml"
    config_path.write_text("thresholds:\n  fail_on: major\n", encoding="utf-8")

    result = runner.invoke(
        app,
        _check_args(src, out_dir, "--no-judge", "--config", str(config_path)),
    )
    assert result.exit_code == 1
    data = _read_json(out_dir / "report.json")
    assert any(
        issue["severity"] == "major" and issue["status"] == "confirmed"
        for issue in data["issues"]
    )

    result = runner.invoke(
        app,
        _check_args(
            src,
            out_dir,
            "--no-judge",
            "--config",
            str(config_path),
            "--fail-on",
            "never",
        ),
    )
    assert result.exit_code == 0, _combined(result)


def test_invalid_fail_on_from_config_exits_2(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)
    out_dir = tmp_path / "out"
    config_path = tmp_path / "custom.yaml"
    config_path.write_text("thresholds:\n  fail_on: bogus\n", encoding="utf-8")

    result = runner.invoke(
        app,
        _check_args(src, out_dir, "--no-judge", "--config", str(config_path)),
    )
    assert result.exit_code == 2
    assert "错误" in _combined(result)


def test_default_outputs_in_cwd_and_no_sarif_without_flag(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)

    result = runner.invoke(app, ["check", "--source", str(src), "--no-judge"])
    assert result.exit_code == 0, _combined(result)
    files = sorted(path.name for path in tmp_path.iterdir() if path.is_file())
    assert files == ["fix-queue.md", "kblint-report.html", "report.json"]
    assert not (tmp_path / "report.sarif").exists()


def test_judge_ollama_cache_reused_across_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    src = tmp_path / "kb"
    _write_doc(src, "a.md", "travel-a", CONFLICT_A_BODY)
    _write_doc(src, "b.md", "travel-b", CONFLICT_B_BODY)
    out_dir = tmp_path / "out"
    args = _check_args(
        src,
        out_dir,
        "--judge",
        "ollama:qwen3:4b",
        "--judge-base-url",
        "http://localhost:11434",
        "--fail-on",
        "never",
    )
    content = json.dumps(
        {"verdict": "conflict", "reason": "两处金额冲突", "suggestion": "统一报销上限"},
        ensure_ascii=False,
    )

    with respx.mock(assert_all_called=False) as mock:
        tags = mock.get("http://localhost:11434/api/tags").mock(
            return_value=httpx.Response(200, json={"models": [{"name": "qwen3:4b"}]})
        )
        chat = mock.post("http://localhost:11434/api/chat").mock(
            return_value=httpx.Response(200, json={"message": {"content": content}})
        )

        first = runner.invoke(app, args)
        assert first.exit_code == 0, _combined(first)
        first_data = _read_json(out_dir / "report.json")
        assert first_data["judge_meta"]["enabled"] is True
        assert first_data["judge_meta"]["model"] == "qwen3:4b"
        assert first_data["judge_meta"]["pairs_judged"] == 1
        assert first_data["judge_meta"]["pairs_failed"] == 0
        assert first_data["judge_meta"]["cache_hits"] == 0
        assert chat.call_count == 1

        second = runner.invoke(app, args)
        assert second.exit_code == 0, _combined(second)
        second_data = _read_json(out_dir / "report.json")
        assert second_data["judge_meta"]["cache_hits"] >= 1
        assert second_data["judge_meta"]["pairs_judged"] == 1
        assert chat.call_count == 1
        assert tags.call_count == 2
        assert (tmp_path / ".kblint" / "cache.json").is_file()


def test_judge_all_calls_failed_exits_2_after_writing_outputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    src = tmp_path / "kb"
    _write_doc(src, "a.md", "travel-a", CONFLICT_A_BODY)
    _write_doc(src, "b.md", "travel-b", CONFLICT_B_BODY)
    out_dir = tmp_path / "out"
    args = _check_args(
        src,
        out_dir,
        "--judge",
        "ollama:qwen3:4b",
        "--judge-base-url",
        "http://localhost:11434",
    )

    with respx.mock(assert_all_called=False) as mock:
        mock.get("http://localhost:11434/api/tags").mock(
            return_value=httpx.Response(200, json={"models": [{"name": "qwen3:4b"}]})
        )
        chat = mock.post("http://localhost:11434/api/chat").mock(
            return_value=httpx.Response(200, json={"message": {"content": "无法判断"}})
        )
        result = runner.invoke(app, args)

    assert result.exit_code == 2
    assert "判官调用全部失败" in _combined(result)
    assert chat.call_count == 2
    data = _read_json(out_dir / "report.json")
    assert data["judge_meta"]["pairs_judged"] == 0
    assert data["judge_meta"]["pairs_failed"] == 1
    assert (out_dir / "kblint-report.html").is_file()
    assert (out_dir / "fix-queue.md").is_file()


def test_judge_base_url_precedence_flag_over_env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://env-ollama.test:11434")
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)
    out_dir = tmp_path / "out"

    with respx.mock(assert_all_called=False) as mock:
        env_tags = mock.get("http://env-ollama.test:11434/api/tags").mock(
            return_value=httpx.Response(200, json={"models": [{"name": "qwen3:4b"}]})
        )
        flag_tags = mock.get("http://flag-ollama.test:11434/api/tags").mock(
            return_value=httpx.Response(200, json={"models": [{"name": "qwen3:4b"}]})
        )

        result = runner.invoke(
            app,
            _check_args(src, out_dir, "--judge", "ollama:qwen3:4b"),
        )
        assert result.exit_code == 0, _combined(result)
        assert env_tags.call_count == 1
        assert flag_tags.call_count == 0

        result = runner.invoke(
            app,
            _check_args(
                src,
                out_dir,
                "--judge",
                "ollama:qwen3:4b",
                "--judge-base-url",
                "http://flag-ollama.test:11434",
            ),
        )
        assert result.exit_code == 0, _combined(result)
        assert flag_tags.call_count == 1
        assert env_tags.call_count == 1


def test_resolved_source_replaces_config_source_for_metadata_rule(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)
    out_dir = tmp_path / "out"
    config_path = tmp_path / "kblint.yaml"
    config_path.write_text(
        "source:\n"
        "  type: qdrant\n"
        "  url: http://127.0.0.1:6333\n"
        "  collection: c\n"
        "  required_metadata: [owner]\n",
        encoding="utf-8",
    )

    result = runner.invoke(
        app,
        _check_args(
            src, out_dir, "--no-judge", "--fail-under", "100", "--config", str(config_path)
        ),
    )
    assert result.exit_code == 0, _combined(result)
    data = _read_json(out_dir / "report.json")
    assert data["score"] == 100
    assert data["source_label"] == f"files:{src}"
    raw = (out_dir / "report.json").read_text(encoding="utf-8")
    assert "owner" not in raw


def test_output_write_oserror_exits_2_with_chinese_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)
    out_dir = tmp_path / "out"
    blocker = tmp_path / "blocker.txt"
    blocker.write_text("not a directory", encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "check",
            "--source",
            str(src),
            "--no-judge",
            "--out",
            str(blocker / "r.html"),
            "--json",
            str(out_dir / "report.json"),
            "--fix-queue",
            str(out_dir / "fix-queue.md"),
        ],
    )
    assert result.exit_code == 2
    combined = _combined(result)
    assert "错误" in combined
    assert "无法写出报告" in combined
    assert "Traceback" not in combined
    assert not (out_dir / "report.json").exists()


def test_env_ollama_base_url_used_when_config_judge_omits_base_url(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://judge-host.test:11434")
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)
    out_dir = tmp_path / "out"
    (tmp_path / "kblint.yaml").write_text(
        "judge:\n  model: qwen3:4b\n",
        encoding="utf-8",
    )

    with respx.mock(assert_all_called=False) as mock:
        tags = mock.get("http://judge-host.test:11434/api/tags").mock(
            return_value=httpx.Response(200, json={"models": [{"name": "qwen3:4b"}]})
        )
        localhost_tags = mock.get("http://localhost:11434/api/tags").mock(
            return_value=httpx.Response(500, text="should not be called")
        )
        result = runner.invoke(app, _check_args(src, out_dir))
        assert result.exit_code == 0, _combined(result)
        assert tags.call_count == 1
        assert localhost_tags.call_count == 0

    data = _read_json(out_dir / "report.json")
    assert data["judge_meta"]["enabled"] is True
    assert data["judge_meta"]["model"] == "qwen3:4b"


def test_config_judge_unsupported_provider_exits_2(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "kb"
    _write_doc(src, "policy.md", "handbook", CLEAN_BODY)
    out_dir = tmp_path / "out"
    (tmp_path / "kblint.yaml").write_text(
        "judge:\n  provider: openai\n  model: gpt-4o-mini\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, _check_args(src, out_dir))
    assert result.exit_code == 2
    combined = _combined(result)
    assert "错误" in combined
    assert "openai" in combined
    assert "ollama" in combined
    assert not (out_dir / "report.json").exists()
