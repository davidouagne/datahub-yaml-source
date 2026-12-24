"""Stale entity removal is held back when a document fails to parse or build (#257).

Seam: real pipeline runs over the same tree, sharing a file state provider. What is
soft-deleted is read from the sink's output.
"""

import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from datahub.ingestion.run.pipeline import Pipeline

from datahub_yaml_source.yaml_source_report import YamlSourceReport

FAILS_TO_BUILD = "kind: DATASET\nname: a\nplatform: postgres\ntags: ['']\n"
FAILS_TO_PARSE = "kind: DATASET\nname: [1]\nplatform: postgres\n"
NOT_YAML = "kind: [\n"
UNREADABLE = b"\xff\xfe\xff"

Run = Callable[[], tuple[set[str], YamlSourceReport]]


def _urn(name: str) -> str:
    return f"urn:li:dataset:(urn:li:dataPlatform:postgres,{name},PROD)"


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A tree of three datasets, `a`, `b` and `c`, one per file."""
    directory = tmp_path / "tree"
    directory.mkdir()
    for name in "abc":
        (directory / f"{name}.yml").write_text(f"kind: DATASET\nname: {name}\nplatform: postgres\n")
    return directory


@pytest.fixture
def run(tmp_path: Path, tree: Path) -> Run:
    """Ingest the tree; return the URNs soft-deleted and the source's report."""

    def _run() -> tuple[set[str], YamlSourceReport]:
        output = Path(os.path.relpath(tmp_path / "output.json"))
        pipeline = Pipeline.create(
            {
                "pipeline_name": "stale-removal-test",
                "source": {
                    "type": "yaml",
                    "config": {
                        "path": str(tree),
                        "stateful_ingestion": {
                            "enabled": True,
                            "remove_stale_metadata": True,
                            # One entity is a large part of such a small tree.
                            "fail_safe_threshold": 100,
                            "state_provider": {
                                "type": "file",
                                "config": {
                                    "filename": os.path.relpath(tmp_path / "state.json"),
                                },
                            },
                        },
                    },
                },
                "sink": {"type": "file", "config": {"filename": str(output)}},
            }
        )
        pipeline.run()
        pipeline.raise_from_status()
        records = json.loads(output.read_text(encoding="utf-8"))
        removed = {
            r["entityUrn"]
            for r in records
            if r["aspectName"] == "status" and r["aspect"]["json"]["removed"]
        }
        report = pipeline.source.get_report()
        assert isinstance(report, YamlSourceReport)
        return removed, report

    return _run


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(FAILS_TO_BUILD.encode(), id="build"),
        pytest.param(FAILS_TO_PARSE.encode(), id="invalid-document"),
        pytest.param(NOT_YAML.encode(), id="not-yaml"),
        pytest.param(UNREADABLE, id="unreadable-file"),
    ],
)
def test_nothing_is_removed_while_a_document_fails(tree: Path, run: Run, broken: bytes):
    valid = (tree / "a.yml").read_bytes()
    assert run()[0] == set()

    # `a` breaks in the same run where `b` is really removed from the tree.
    (tree / "a.yml").write_bytes(broken)
    (tree / "b.yml").unlink()
    removed, report = run()

    assert removed == set()
    assert not report.failures
    (held_back,) = [w for w in report.warnings if "stale entity removal" in (w.title or "")]
    assert "failed to parse or build" in str(held_back)
    assert report.stale_removal_kept_entities == 2

    # Still held back as long as `a` fails: `b` stays in the saved state.
    assert run()[0] == set()

    (tree / "a.yml").write_bytes(valid)
    assert run()[0] == {_urn("b")}
    assert run()[0] == set()


def test_a_run_without_failed_documents_still_removes_stale_entities(tree: Path, run: Run):
    run()
    # Another Document problem than a failed document doesn't hold anything back.
    (tree / "a.yml").write_text("kind: DATASET\nname: a\nplatform: postgres\ntags: [undeclared]\n")
    (tree / "b.yml").unlink()

    removed, report = run()

    assert removed == {_urn("b")}
    assert len(report.dangling_references) == 1
    assert list(report.stale_removal_kept_scopes) == []


def test_several_failed_documents_hold_removal_back_once(tree: Path, run: Run):
    run()
    (tree / "a.yml").write_text(FAILS_TO_BUILD)
    (tree / "b.yml").write_text(FAILS_TO_PARSE)

    removed, report = run()

    assert removed == set()
    assert len(list(report.stale_removal_kept_scopes)) == 1


def test_an_entity_is_kept_when_its_document_fails_after_its_first_aspect(tree: Path, run: Run):
    application = "kind: APPLICATION\nid: app\nname: App\n"
    (tree / "app.yml").write_text(application)
    run()
    (tree / "app.yml").write_text(application + "tags: ['']\n")

    removed, report = run()

    assert removed == set()
    assert report.stale_removal_kept_entities == 1
