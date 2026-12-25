import pytest

from kblint.config import (
    ConfigError,
    JudgeConfig,
    KblintConfig,
    RuleOptions,
    SourceConfig,
    Thresholds,
    load_config,
)
from kblint.models import Severity


def test_defaults():
    c = KblintConfig()
    assert c.max_candidates == 200 and c.rules.chunk_max_chars == 500 and c.rules.chunk_overlap == 50
    assert c.thresholds.fail_on == "critical" and c.thresholds.fail_under is None
    assert c.judge is None and c.disable == [] and c.severity == {}


def test_nested_defaults():
    s = SourceConfig()
    assert s.type == "files" and s.path == "."
    assert s.base_url is None and s.dataset_id is None and s.api_key_env == "DIFY_API_KEY"
    assert s.url is None and s.collection is None and s.text_field == "page_content"
    assert s.field_map == {} and s.required_metadata == []

    j = JudgeConfig()
    assert j.provider == "ollama" and j.model == "qwen3:4b"
    assert j.base_url == "http://localhost:11434" and j.max_pairs == 100

    t = Thresholds()
    assert t.fail_under is None and t.fail_on == "critical" and t.fail_on_unverified is False

    r = RuleOptions()
    assert r.chunk_max_chars == 500 and r.chunk_overlap == 50 and r.stale_max_age_days == 365
    assert r.near_duplicate_threshold == 0.8 and r.paraphrase_min_similarity == 0.55
    assert r.min_duplicate_chars == 20 and r.tiny_chunk_chars == 30 and r.huge_chunk_chars == 1500
    assert r.garbage_ratio_minor == 0.02 and r.garbage_ratio_major == 0.10
    assert r.boilerplate_min_docs == 3 and r.boilerplate_doc_ratio == 0.4

    c = KblintConfig()
    assert c.source is None and c.thresholds == t and c.rules == r


def test_load_yaml(tmp_path):
    p = tmp_path / "kblint.yaml"
    p.write_text("judge:\n  model: qwen3:8b\ndisable: [KB-NOI-003]\nseverity:\n  KB-DUP-001: minor\n", encoding="utf-8")
    c = load_config(p)
    assert c.judge.model == "qwen3:8b" and c.disable == ["KB-NOI-003"] and c.severity["KB-DUP-001"].value == "minor"


def test_missing_explicit_config_raises(tmp_path):
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nope.yaml")


def test_severity_coerces_to_enum_member(tmp_path):
    p = tmp_path / "kblint.yaml"
    p.write_text("severity:\n  KB-DUP-001: minor\n", encoding="utf-8")
    c = load_config(p)
    assert c.severity["KB-DUP-001"] is Severity.MINOR


def test_yaml_overrides_nested_options(tmp_path):
    p = tmp_path / "kblint.yaml"
    p.write_text(
        "source:\n"
        "  type: dify\n"
        "  base_url: http://localhost/v1\n"
        "  dataset_id: ds1\n"
        "judge:\n"
        "  model: qwen3:8b\n"
        "  max_pairs: 5\n"
        "thresholds:\n"
        "  fail_under: 80\n"
        "  fail_on: major\n"
        "  fail_on_unverified: true\n"
        "rules:\n"
        "  chunk_max_chars: 300\n"
        "  near_duplicate_threshold: 0.9\n"
        "max_candidates: 50\n",
        encoding="utf-8",
    )
    c = load_config(p)
    assert c.source.type == "dify" and c.source.dataset_id == "ds1"
    assert c.judge.model == "qwen3:8b" and c.judge.max_pairs == 5
    assert c.judge.provider == "ollama" and c.judge.base_url == "http://localhost:11434"
    assert c.thresholds.fail_under == 80 and c.thresholds.fail_on == "major"
    assert c.thresholds.fail_on_unverified is True
    assert c.rules.chunk_max_chars == 300 and c.rules.near_duplicate_threshold == 0.9
    assert c.rules.chunk_overlap == 50
    assert c.max_candidates == 50


def test_load_none_reads_cwd_yaml(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "kblint.yaml").write_text("max_candidates: 7\n", encoding="utf-8")
    assert load_config(None).max_candidates == 7


def test_load_none_defaults_without_cwd_yaml(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert load_config(None) == KblintConfig()


def test_empty_yaml_yields_defaults(tmp_path):
    p = tmp_path / "kblint.yaml"
    p.write_text("", encoding="utf-8")
    assert load_config(p) == KblintConfig()


def test_invalid_yaml_raises_config_error(tmp_path):
    p = tmp_path / "kblint.yaml"
    p.write_text("judge: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)


def test_non_mapping_yaml_raises_config_error(tmp_path):
    p = tmp_path / "kblint.yaml"
    p.write_text("- just\n- a list\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)


def test_invalid_config_value_raises_config_error(tmp_path):
    p = tmp_path / "kblint.yaml"
    p.write_text("severity:\n  KB-DUP-001: bogus\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)


@pytest.mark.parametrize(
    ("content", "key"),
    [
        ("bogus_top_level: 1\n", "bogus_top_level"),
        ("thresholds:\n  bogus_threshold: 1\n", "bogus_threshold"),
        ("rules:\n  bogus_rule_option: 1\n", "bogus_rule_option"),
        ("source:\n  bogus_source_key: 1\n", "bogus_source_key"),
        ("judge:\n  bogus_judge_key: 1\n", "bogus_judge_key"),
    ],
)
def test_unknown_yaml_keys_raise_config_error(tmp_path, content, key):
    p = tmp_path / "kblint.yaml"
    p.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError) as excinfo:
        load_config(p)
    message = str(excinfo.value)
    assert "配置文件内容无效" in message
    assert key in message


def test_sample_config_from_init_loads(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from kblint.cli import app

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(app, ["init", "--path", str(tmp_path / "kblint.yaml")])
    assert result.exit_code == 0, result.output
    config = load_config(tmp_path / "kblint.yaml")
    assert config.source is not None and config.source.type == "files"
    assert config.judge is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"chunk_max_chars": 0},
        {"chunk_overlap": -1},
        {"chunk_overlap": 500},
        {"near_duplicate_threshold": 0},
        {"near_duplicate_threshold": 1.1},
        {"paraphrase_min_similarity": 0.9},
        {"tiny_chunk_chars": 2000},
        {"chunk_max_chars": 2000},
        {"garbage_ratio_minor": 0.5},
        {"boilerplate_min_docs": 0},
    ],
)
def test_rule_options_reject_invalid_values(kwargs):
    with pytest.raises(ValueError):
        RuleOptions(**kwargs)


def test_negative_max_candidates_rejected():
    with pytest.raises(ValueError):
        KblintConfig(max_candidates=-1)
    with pytest.raises(ValueError):
        JudgeConfig(max_pairs=-1)


def test_sample_config_judge_omits_hardcoded_base_url():
    from kblint.cli import SAMPLE_CONFIG

    assert "# base_url 不写时优先读环境变量 OLLAMA_BASE_URL" in SAMPLE_CONFIG
    assert "\n#   base_url: http://localhost:11434" not in SAMPLE_CONFIG
