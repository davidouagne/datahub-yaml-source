"""With `git_info`, a strict run fails on the Document problem, not on the clone (#252).
Seam: `YamlSource.get_workunits_internal`, with a stand-in for the clone."""

import shutil
import tempfile

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from conftest import CloneStandIn
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlGitInfo, YamlSourceConfig

LOADING_PROBLEMS = {
    "unknown field": ("kind: TAG\nname: pii\nnot_a_field: x\n", "not_a_field"),
    "unparseable document": ("not: [valid\n", "Failed to parse YAML"),
    "repeated key": ("kind: TAG\nname: pii\nname: gdpr\n", "key 'name' already set on line 2"),
}


def _source(*, strict: bool = True) -> YamlSource:
    return YamlSource(
        YamlSourceConfig(
            git_info=YamlGitInfo(repo="https://github.com/aphp/datahub-sample"),
            check_credentials=False,
            fail_on_unresolved_reference=strict,
        ),
        PipelineContext(run_id="t"),
    )


@pytest.mark.parametrize("case", LOADING_PROBLEMS)
def test_a_strict_run_fails_on_the_actual_problem(clone: CloneStandIn, case: str):
    document, problem = LOADING_PROBLEMS[case]
    (clone.repository / "a.yml").write_text(document)
    source = _source()

    with pytest.raises(ConfigurationError, match=problem):
        list(source.get_workunits_internal())

    assert not source.report.failures


def test_a_clone_failure_is_reported_as_one_and_emits_nothing(clone: CloneStandIn):
    clone.error = RuntimeError("SSH authentication failed")
    source = _source()

    assert list(source.get_workunits_internal()) == []
    (failure,) = source.report.failures
    assert failure.title == "Failed to clone git_info repository"
    assert "SSH authentication failed" in str(failure)


def test_an_error_that_is_not_the_clones_is_not_reported_as_one(
    clone: CloneStandIn, monkeypatch: pytest.MonkeyPatch
):
    def load(*_: object, **__: object) -> None:
        raise RuntimeError("not the clone")

    monkeypatch.setattr("datahub_yaml_source.yaml_source.load_repository", load)
    source = _source()

    with pytest.raises(RuntimeError, match="not the clone"):
        list(source.get_workunits_internal())

    assert not source.report.failures


@pytest.mark.parametrize("strict", [True, False], ids=["strict", "not strict"])
def test_a_checkout_that_cannot_be_deleted_changes_nothing(
    clone: CloneStandIn, monkeypatch: pytest.MonkeyPatch, strict: bool
):
    # Windows refuses to delete a file that another process, such as git, still holds.
    # `rmtree` ignores the error or raises it, as its caller asks.
    real_rmtree = shutil.rmtree

    def rmtree(path: str, ignore_errors: bool = False, **handlers: object) -> None:
        error = OSError("in use")
        real_rmtree(path, ignore_errors=True)
        if not ignore_errors and (onexc := handlers.get("onexc")) is not None:
            onexc(None, path, error)
        elif not ignore_errors and (onerror := handlers.get("onerror")) is not None:
            onerror(None, path, (OSError, error, None))

    monkeypatch.setattr(tempfile._shutil, "rmtree", rmtree)
    (clone.repository / "a.yml").write_text(LOADING_PROBLEMS["unknown field"][0])
    source = _source(strict=strict)

    if strict:
        with pytest.raises(ConfigurationError, match="not_a_field"):
            list(source.get_workunits_internal())
    else:
        assert {wu.get_urn() for wu in source.get_workunits_internal()} == {"urn:li:tag:pii"}
    assert not source.report.failures
