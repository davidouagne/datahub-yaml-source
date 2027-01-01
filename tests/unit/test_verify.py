"""The receipt command, from the recipe to the exit code (#301). Seam: `verify.main`, with a
server that notes each request."""

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.api.common import PipelineContext
from fake_gms import FakeGms, serving

from conftest import CloneStandIn
from datahub_yaml_source import minimum_server_version, verify
from datahub_yaml_source.compiling import compile_documents
from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.path_entries import LocalPathEntry
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig
from datahub_yaml_source.yaml_source_report import YamlSourceReport

TREE = """\
kind: TAG
name: pii
description: Personal data
---
kind: DATASET
platform: postgres
name: t
description: A table
---
aspectName: DATASET_PROFILE
dataset: {platform: postgres, name: t}
timestampMillis: 1
rowCount: 1
---
aspectName: DATASET_PROFILE
dataset: {platform: postgres, name: t}
timestampMillis: 2
rowCount: 2
"""
TAG = ("urn:li:tag:pii", "tagProperties")
PROFILE = ("urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)", "datasetProfile")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    path = tmp_path / "tree"
    path.mkdir()
    (path / "a.yml").write_text(TREE)
    return path


@pytest.fixture
def gms(tree: Path) -> Iterator[FakeGms]:
    """A server that holds everything the tree compiles to."""
    report = YamlSourceReport()
    repository = load_repository([LocalPathEntry(str(tree))], report.record_loading_finding)
    compiled = [wu.metadata for wu in compile_documents(repository, None, report)]
    with serving(FakeGms(compiled)) as server:
        yield server


@pytest.fixture
def run(tmp_path: Path, tree: Path, gms: FakeGms):
    def _run(*arguments: str, source: dict[str, Any] | None = None, **recipe: Any) -> int:
        content = {
            "source": {"type": "yaml", "config": {"path": str(tree), **(source or {})}},
            "sink": {"type": "datahub-rest", "config": {"server": gms.url}},
            **recipe,
        }
        path = tmp_path / "recipe.yml"
        path.write_text(yaml.safe_dump(content))
        return verify.main(["-c", str(path), "--timeout", "0", *arguments])

    return _run


def test_a_server_that_holds_everything_gives_0(run, gms: FakeGms, capsys):
    assert run() == 0

    output = capsys.readouterr().out
    assert f"{len(gms.aspects)} confirmed, 0 altered, 0 missing" in output
    assert f"not checked  {' '.join(PROFILE)}: 1 other event" in output
    assert gms.writes == []


FIXTURE = Path(__file__).parents[1] / "integration" / "yaml_source"


def test_a_server_that_holds_what_a_real_run_sent_gives_0(run, capsys):
    # The golden file is what a pipeline gave its sink: compiling here must expect the same.
    golden = json.loads((FIXTURE / "yaml_source_mces_golden.json").read_text(encoding="utf-8"))
    # Without the patch that DataHub adds during the run: a server merges it.
    whole = [mcp for mcp in golden if mcp["changeType"] == "UPSERT"]
    sent = [MetadataChangeProposalWrapper.from_obj_require_wrapper(mcp) for mcp in whole]
    sent.sort(key=lambda mcp: getattr(mcp.aspect, "timestampMillis", 0))  # The latest wins.

    with serving(FakeGms(sent)) as gms:
        sink = {"type": "datahub-rest", "config": {"server": gms.url}}
        code = run(source={"path": str(FIXTURE / "resources")}, sink=sink)

    assert code == 0, capsys.readouterr()
    assert gms.writes == []


def test_what_the_server_adds_is_not_a_difference(run, gms: FakeGms):
    gms.aspects[TAG]["colorHex"] = "#fff"
    gms.aspects["urn:li:tag:other", "tagProperties"] = {"name": "other"}

    assert run() == 0


def test_a_field_that_the_server_trimmed_gives_1_with_its_path(run, gms: FakeGms, capsys):
    del gms.aspects[TAG]["description"]

    assert run() == 1

    output = capsys.readouterr().out
    assert "altered  urn:li:tag:pii tagProperties\n  /description: missing\n" in output
    assert "1 altered, 0 missing" in output
    assert gms.writes == []


@pytest.mark.parametrize("lost", [TAG, PROFILE], ids=["versioned", "timeseries"])
def test_an_aspect_that_the_server_lost_gives_1(run, gms: FakeGms, capsys, lost):
    del gms.aspects[lost]

    assert run() == 1

    assert f"missing  {' '.join(lost)}\n" in capsys.readouterr().out


def _lose(gms: FakeGms, *, entity: str = "", aspect: str = "") -> None:
    for urn, name in list(gms.aspects):
        if urn.startswith(f"urn:li:{entity}:") or name == aspect:
            del gms.aspects[urn, name]


def test_an_entity_that_the_server_is_too_old_for_is_listed_as_skipped(
    run, gms: FakeGms, capsys, monkeypatch
):
    monkeypatch.setitem(minimum_server_version.MINIMUM_SERVER_MINOR_BY_ENTITY, "tag", (1, 11))
    _lose(gms, entity="tag")

    assert run() == 0

    output = capsys.readouterr().out
    assert "skipped  tag: " in output
    assert "needs server 1.11 or newer" in output
    assert f"{len(gms.aspects)} confirmed, 0 altered, 0 missing" in output


def test_an_aspect_that_the_server_is_too_old_for_is_listed_as_skipped(
    run, gms: FakeGms, capsys, monkeypatch
):
    table = minimum_server_version.MINIMUM_SERVER_MINOR_BY_ASPECT
    monkeypatch.setitem(table, "datasetProfile", (1, 11))
    _lose(gms, aspect="datasetProfile")

    assert run() == 0

    output = capsys.readouterr().out
    assert "skipped  datasetProfile: 2 skipped, needs server 1.11 or newer\n" in output
    assert "not checked" not in output  # Neither of the two events was sent.


def test_what_the_server_is_recent_enough_for_is_expected(run, gms: FakeGms, capsys, monkeypatch):
    monkeypatch.setitem(minimum_server_version.MINIMUM_SERVER_MINOR_BY_ENTITY, "tag", (1, 10))
    _lose(gms, entity="tag")

    assert run() == 1

    output = capsys.readouterr().out
    assert f"missing  {' '.join(TAG)}\n" in output
    assert "skipped" not in output


def test_the_version_properties_of_a_release_run_are_listed_as_not_checked(
    run, gms: FakeGms, capsys
):
    # The server of this test holds none of them, nor any frozen version.
    assert run(source={"release_version": "1.2.3"}) == 0

    output = capsys.readouterr().out
    for name in ("t", "t@1.2.3"):
        urn = f"urn:li:dataset:(urn:li:dataPlatform:postgres,{name},PROD)"
        assert output.count(f"not checked  {urn} versionProperties\n") == 1
    assert f"{len(gms.aspects)} confirmed, 0 altered, 0 missing" in output


def test_a_run_without_a_release_has_no_version_properties(run, capsys):
    assert run() == 0

    assert "versionProperties" not in capsys.readouterr().out


def test_a_server_that_a_strict_version_refuses_gives_2(run, gms: FakeGms, capsys):
    gms.version = "v1.6.0"  # Such a run writes nothing.

    assert run(source={"strict_version": True}) == 2

    assert "1.6.0" in capsys.readouterr().err


def test_a_refused_token_gives_2(run, gms: FakeGms, capsys):
    gms.refuses_the_token = True

    assert run() == 2

    assert "401" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("recipe", "reason"),
    [
        ({"transformers": [{"type": "simple_add_dataset_tags", "config": {}}]}, "transformers"),
        ({"sink": {"type": "file", "config": {"filename": "x"}}}, "'file'"),
        ({"source": {"type": "postgres", "config": {}}}, "'postgres'"),
    ],
    ids=["transformers", "another sink", "another source"],
)
def test_a_recipe_that_cannot_be_judged_gives_2(
    tmp_path: Path, tree: Path, gms: FakeGms, capsys, recipe: dict[str, Any], reason: str
):
    path = tmp_path / "recipe.yml"
    content = {
        "source": {"type": "yaml", "config": {"path": str(tree)}},
        "sink": {"type": "datahub-rest", "config": {"server": gms.url}},
    }
    path.write_text(yaml.safe_dump(content | recipe))

    assert verify.main(["-c", str(path)]) == 2

    assert reason in capsys.readouterr().err
    assert gms.requests == []


def test_a_recipe_that_does_not_exist_gives_2(tmp_path: Path, capsys):
    assert verify.main(["-c", str(tmp_path / "gone.yml")]) == 2

    assert "gone.yml" in capsys.readouterr().err


@pytest.mark.parametrize(
    "problem",
    ["kind: TAG\nname: x\nunknown: 1\n", "kind: DATA_PRODUCT\nid: p\nname: P\ntags: [gone]\n"],
    ids=["while loading", "while compiling"],
)
def test_a_document_problem_gives_2_when_the_recipe_is_strict(run, tree: Path, capsys, problem):
    (tree / "b.yml").write_text(problem)

    assert run() == 2  # By default.

    assert "Document problem" in capsys.readouterr().err


def test_a_document_problem_is_only_counted_when_the_recipe_is_not_strict(run, tree: Path, capsys):
    (tree / "b.yml").write_text("kind: TAG\n")  # No name: the run emits nothing of it either.

    assert run(source={"fail_on_unresolved_reference": False}) == 0

    assert "1 Document problem" in capsys.readouterr().out


def test_an_aspect_that_the_run_leaves_out_is_not_expected(run, tree: Path, capsys):
    (tree / "b.yml").write_text(
        "kind: STRUCTURED_PROPERTY\nqualifiedName: x\nvalueType: string\n"
        "allowedValues: [{value: low}]\n---\n"
        "kind: DOMAIN\nid: d\nname: D\nstructuredProperties: {x: medium}\n"
    )
    source = YamlSource(
        YamlSourceConfig(
            path=str(tree), check_credentials=False, fail_on_unresolved_reference=False
        ),
        PipelineContext(run_id="t"),
    )
    sent = [wu.metadata for wu in source.get_workunits_internal()]

    with serving(FakeGms(sent)) as gms:
        sink = {"type": "datahub-rest", "config": {"server": gms.url}}
        code = run(source={"fail_on_unresolved_reference": False}, sink=sink)

    output = capsys.readouterr().out
    assert code == 0, output
    assert "1 Document problem" in output
    assert "structuredProperties" not in output
    assert ("urn:li:domain:d", "domainProperties") in gms.aspects


def test_an_unusable_path_entry_gives_2(run, tree: Path, capsys):
    # What it should hold is unknown, so nothing can be said to be confirmed.
    assert run(source={"path": [str(tree), str(tree / "gone")]}) == 2

    assert "gone" in capsys.readouterr().err


def test_a_tree_without_a_document_gives_2(run, tree: Path, capsys):
    (tree / "a.yml").write_text("")

    assert run() == 2

    assert "nothing to check" in capsys.readouterr().err


def test_the_commit_checked_is_shown(run, gms: FakeGms, clone: CloneStandIn, capsys):
    (clone.repository / "a.yml").write_text(TREE)

    def git(*arguments: str) -> str:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.org"]
        command = ["git", *identity, *arguments]
        return subprocess.run(
            command, cwd=clone.repository, check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "--quiet")
    git("add", ".")
    git("commit", "--quiet", "--no-gpg-sign", "-m", "x")

    assert run(source={"path": ".", "git_info": {"repo": "https://github.com/a/b"}}) == 0

    assert f"Commit checked: {git('rev-parse', 'HEAD')}\n" in capsys.readouterr().out


def test_a_clone_that_fails_gives_2(run, clone: CloneStandIn, capsys):
    clone.error = RuntimeError("SSH authentication failed")

    assert run(source={"path": ".", "git_info": {"repo": "https://github.com/a/b"}}) == 2

    assert "SSH authentication failed" in capsys.readouterr().err


@pytest.mark.parametrize("timeout", ["nan", "inf", "-1", "soon"])
def test_a_timeout_must_be_a_number_of_seconds(timeout: str, capsys):
    with pytest.raises(SystemExit) as exited:
        verify.main(["-c", "recipe.yml", "--timeout", timeout])

    assert exited.value.code == 2
    assert "--timeout" in capsys.readouterr().err


def test_a_name_that_the_console_cannot_show_does_not_stop_the_report(
    tmp_path: Path, tree: Path, gms: FakeGms
):
    (tree / "b.yml").write_text("kind: TAG\nname: \u0142\u2192\n", encoding="utf-8")
    path = tmp_path / "recipe.yml"
    sink = {"type": "datahub-rest", "config": {"server": gms.url}}
    source = {"type": "yaml", "config": {"path": str(tree)}}
    path.write_text(yaml.safe_dump({"source": source, "sink": sink}))

    command = [sys.executable, "-m", "datahub_yaml_source.verify", "-c", str(path)]
    done = subprocess.run(
        [*command, "--timeout", "0"],
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        capture_output=True,
        text=True,
        encoding="cp1252",
        check=False,
    )

    assert done.returncode == 1
    assert "missing  urn:li:tag:\\u0142\\u2192" in done.stdout
    assert "1 missing" in done.stdout or "2 missing" in done.stdout
