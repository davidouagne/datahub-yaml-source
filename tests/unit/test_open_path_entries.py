"""Opening the entries of `path`, git checkout included (issue #326).

Seams: `YamlSourceConfig.open_path_entries` and `YamlSource.test_connection`, with a stand-in for the clone.
"""

import sys
from pathlib import Path

import pytest

from conftest import CloneStandIn
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import GitCloneError, YamlSourceConfig

GIT_INFO = {"repo": "https://github.com/aphp/datahub-sample"}


def _config(**config: object) -> YamlSourceConfig:
    return YamlSourceConfig.model_validate({"check_credentials": False, **config})


def test_without_git_info_nothing_is_cloned(tmp_path: Path, clone: CloneStandIn):
    (tmp_path / "a.yml").write_text("kind: TAG\nname: a\n")

    with _config(path=str(tmp_path)).open_path_entries() as opened:
        (entry,) = opened.entries
        assert entry.list_files().files == [str(tmp_path / "a.yml")]

    assert opened.checkout is None
    assert clone.checkouts == []


def test_without_git_info_the_git_extra_is_not_needed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    for module in ("git", "datahub.ingestion.source.git.git_import"):
        monkeypatch.setitem(sys.modules, module, None)  # Importing it raises ImportError.

    with _config(path=str(tmp_path)).open_path_entries() as opened:
        opened.entries[0].check()


def test_the_checkout_lasts_as_long_as_the_entries_are_open(clone: CloneStandIn):
    (clone.repository / "sub").mkdir()
    (clone.repository / "sub" / "a.yml").write_text("kind: TAG\nname: a\n")

    with _config(git_info=GIT_INFO, path="sub").open_path_entries() as opened:
        (entry,) = opened.entries
        (file,) = entry.list_files().files
        assert entry.read(file, None).startswith(b"kind: TAG")
        assert opened.checkout == clone.checkouts[0]
        assert Path(file).is_relative_to(opened.checkout)

    assert len(clone.checkouts) == 1
    assert not clone.checkouts[0].parent.exists()


def test_an_error_while_the_entries_are_open_goes_through_and_the_checkout_is_deleted(
    clone: CloneStandIn,
):
    with (
        pytest.raises(RuntimeError, match="not the clone"),
        _config(git_info=GIT_INFO).open_path_entries(),
    ):
        raise RuntimeError("not the clone")

    assert not clone.checkouts[0].parent.exists()


def test_a_clone_failure_is_an_error_of_its_own(clone: CloneStandIn):
    clone.error = RuntimeError("Repository not found")

    with (
        pytest.raises(GitCloneError) as raised,
        _config(git_info=GIT_INFO).open_path_entries(),
    ):
        pytest.fail("nothing to open")

    assert str(raised.value) == "Could not clone git_info repository: Repository not found"
    assert raised.value.__cause__ is clone.error
    assert not clone.checkouts[0].parent.exists()


def test_test_connection_deletes_its_checkout(clone: CloneStandIn):
    report = YamlSource.test_connection({"git_info": GIT_INFO, "check_credentials": False})

    assert report.basic_connectivity is not None and report.basic_connectivity.capable
    assert not clone.checkouts[0].parent.exists()
