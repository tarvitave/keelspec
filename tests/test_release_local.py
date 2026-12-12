"""scripts/release_local.py: the checks that stand between a tag and a manual upload."""
from __future__ import annotations

import importlib.util
import pathlib

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "release_local", pathlib.Path(__file__).resolve().parent.parent / "scripts" / "release_local.py")
rl = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(rl)


def test_version_from_tag():
    assert rl.version_from_tag("v1.0.2") == "1.0.2"
    assert rl.version_from_tag("v2.0.0rc1") == "2.0.0rc1"
    for bad in ("1.0.2", "v1.0", "release-1.0.2", "v1.0.2-dirty"):
        with pytest.raises(rl.ReleaseError):
            rl.version_from_tag(bad)


def test_pyproject_version():
    assert rl.pyproject_version('[project]\nname = "keelspec"\nversion = "1.0.1"\n') == "1.0.1"
    with pytest.raises(rl.ReleaseError):
        rl.pyproject_version('[project]\nname = "keelspec"\n')


def test_dist_version():
    assert rl.dist_version(pathlib.Path("keelspec-1.0.1-py3-none-any.whl")) == "1.0.1"
    assert rl.dist_version(pathlib.Path("keelspec-1.0.1.tar.gz")) == "1.0.1"
    with pytest.raises(rl.ReleaseError):
        rl.dist_version(pathlib.Path("other-1.0.1.tar.gz"))


def test_compare_with_pypi():
    local = {"a.whl": "1" * 64, "a.tar.gz": "2" * 64}
    assert rl.compare_with_pypi(local, dict(local)) == []
    problems = rl.compare_with_pypi(local, {"a.whl": "9" * 64, "b.whl": "3" * 64})
    assert any("a.whl differs" in p for p in problems)
    assert any("b.whl is on PyPI but was not built here" in p for p in problems)
    assert any("a.tar.gz was built here but is not on PyPI" in p for p in problems)


def test_upload_command_names_the_dist_and_the_token_user(tmp_path):
    cmd = rl.upload_command(tmp_path)
    assert cmd.startswith("python -m twine upload --username __token__ ")
    assert str(tmp_path) in cmd


def test_build_refuses_a_bad_tag_before_doing_anything(tmp_path, capsys):
    assert rl.main(["build", "not-a-tag", "--out", str(tmp_path / "out")]) == 1
    assert "not a release tag" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_build_refuses_a_missing_tag(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(rl, "_missing_tools", lambda: [])
    assert rl.main(["build", "v99.99.99", "--out", str(tmp_path / "out")]) == 1
    assert "failed" in capsys.readouterr().err
