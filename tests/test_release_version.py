"""发布版本校验脚本测试：稳定 tag、版本一致性与错误诊断。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_release_version as crv


def test_repo_versions_are_consistent_and_stable_tag_passes():
    versions = crv.read_project_versions(ROOT)
    version = versions["pyproject.toml"]
    assert set(versions.values()) == {version}
    assert crv.check_release_tag(f"v{version}", ROOT) == version


@pytest.mark.parametrize(
    "tag",
    ["v0.2", "0.2.0", "v0.2.0-rc.1", "v-test", "", "v1.2.3.4"],
)
def test_non_stable_or_malformed_tags_are_rejected(tag):
    with pytest.raises(crv.ReleaseVersionError):
        crv.check_release_tag(tag, ROOT)


def test_tag_version_mismatch_is_rejected():
    versions = crv.read_project_versions(ROOT)
    wrong = "v9.9.9"
    assert versions["pyproject.toml"] != "9.9.9"
    with pytest.raises(crv.ReleaseVersionError, match="不一致"):
        crv.check_release_tag(wrong, ROOT)


def test_main_returns_exit_codes(capsys):
    version = crv.read_project_versions(ROOT)["pyproject.toml"]
    assert crv.main(["--tag", f"v{version}", "--root", str(ROOT)]) == 0
    assert "校验通过" in capsys.readouterr().out
    assert crv.main(["--tag", "v0.2.0-rc.1", "--root", str(ROOT)]) == 1
    assert "错误" in capsys.readouterr().err
