"""Stale entity removal is held back when a document fails to parse or build (#257), or when
an S3 prefix matches nothing (#278), but not when
an entry no longer holds a YAML file (#280).

Seam: real pipeline runs over the same tree, sharing a file state provider. What is
soft-deleted is read from the sink's output.
"""

import io
import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from datahub.ingestion.run.pipeline import Pipeline
from datahub.ingestion.source.aws.aws_common import AwsConnectionConfig

from datahub_yaml_source.yaml_source_report import YamlSourceReport

FAILS_TO_BUILD = "kind: DATASET\nname: a\nplatform: postgres\ntags: ['']\n"
FAILS_TO_PARSE = "kind: DATASET\nname: [1]\nplatform: postgres\n"
NOT_YAML = "kind: [\n"
INVALID_DATE = "kind: DATASET\nname: a\nplatform: postgres\ndescription: 2024-13-45\n"
UNREADABLE = b"\xff\xfe\xff"

Run = Callable[..., tuple[set[str], YamlSourceReport]]


def _kept(report: YamlSourceReport) -> list[str]:
    """The context of each warning about entities kept from stale entity removal."""
    return [
        context
        for warning in report.warnings
        if "stale entity removal" in (warning.title or "")
        for context in warning.context
    ]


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
    """Ingest the tree, and the entries of `also`; return the URNs soft-deleted and the
    source's report."""

    def _run(*also: str, fails: bool = False) -> tuple[set[str], YamlSourceReport]:
        output = Path(os.path.relpath(tmp_path / "output.json"))
        pipeline = Pipeline.create(
            {
                "pipeline_name": "stale-removal-test",
                "source": {
                    "type": "yaml",
                    "config": {
                        "path": [str(tree), *also],
                        "fail_on_unresolved_reference": False,
                        "aws_connection": {},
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
        if not fails:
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
        pytest.param(INVALID_DATE.encode(), id="invalid-date"),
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
    assert _kept(report) == ["entities kept: 2"]
    # The valid document is emitted all the same.
    output = json.loads((tree.parent / "output.json").read_text(encoding="utf-8"))
    assert {r["entityUrn"] for r in output if r["entityType"] == "dataset"} == {_urn("c")}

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
    assert _kept(report) == []


def test_several_failed_documents_hold_removal_back_once(tree: Path, run: Run):
    run()
    (tree / "a.yml").write_text(FAILS_TO_BUILD)
    (tree / "b.yml").write_text(FAILS_TO_PARSE)

    removed, report = run()

    assert removed == set()
    assert _kept(report) == ["entities kept: 2"]


def test_an_entity_is_kept_when_its_document_fails_after_its_first_aspect(tree: Path, run: Run):
    application = "kind: APPLICATION\nid: app\nname: App\n"
    (tree / "app.yml").write_text(application)
    run()
    (tree / "app.yml").write_text(application + "tags: ['']\n")

    removed, report = run()

    assert removed == set()
    assert _kept(report) == ["entities kept: 1"]


def test_nothing_is_removed_when_an_s3_prefix_matches_nothing(
    run: Run, monkeypatch: pytest.MonkeyPatch
):
    bucket = {"meta/s3.yml": b"kind: DATASET\nname: from_s3\nplatform: postgres\n"}

    class _S3Client:
        def get_paginator(self, operation_name: str) -> "_S3Client":
            return self

        def paginate(self, Bucket: str, Prefix: str) -> list[dict]:
            return [{"Contents": [{"Key": key} for key in bucket]}] if bucket else [{}]

        def get_object(self, Bucket: str, Key: str) -> dict:
            return {"Body": io.BytesIO(bucket[Key])}

    monkeypatch.setattr(AwsConnectionConfig, "get_s3_client", lambda self: _S3Client())
    _, first = run("s3://bucket/meta/")
    assert first.files_scanned == 4
    bucket.clear()

    removed, report = run("s3://bucket/meta/", fails=True)

    assert removed == set()
    (failure,) = report.failures
    assert "s3://bucket/meta/" in str(failure.context)


def test_entities_of_an_entry_that_became_empty_are_removed_and_the_entry_is_named(
    tmp_path: Path, run: Run
):
    # Deleting the last file may be intended: the warning explains, it holds nothing back.
    entry = tmp_path / "other"
    entry.mkdir()
    (entry / "d.yml").write_text("kind: DATASET\nname: d\nplatform: postgres\n")
    run(str(entry))
    (entry / "d.yml").unlink()

    removed, report = run(str(entry))

    assert removed == {_urn("d")}
    (warning,) = report.warnings
    assert warning.title == "No YAML files found"
    assert list(warning.context) == [str(entry)]


def test_a_column_whose_only_aspect_is_left_out_is_kept(tree: Path, run: Run):
    definition = (
        "kind: STRUCTURED_PROPERTY\nqualifiedName: x\nvalueType: string\n"
        "allowedValues: [{value: low}]\n"
    )
    (tree / "x.yml").write_text(definition)

    def write_columns(**values: str) -> None:
        fields = "".join(
            f"    - {{fieldPath: {name}, type: string, structuredProperties: {{x: {value}}}}}\n"
            for name, value in values.items()
        )
        text = f"kind: DATASET\nname: a\nplatform: postgres\nschema:\n  fields:\n{fields}"
        (tree / "a.yml").write_text(text)

    def column(name: str) -> str:
        return f"urn:li:schemaField:({_urn('a')},{name})"

    write_columns(kept="low", gone="low")
    run()

    # A column never emitted before (`new`) isn't saved as one that was.
    write_columns(kept="medium", new="medium")
    (tree / "b.yml").unlink()
    removed, report = run()

    assert removed == {column("gone"), _urn("b")}
    assert _kept(report) == []

    # Still known as emitted: it is removed once it is really gone.
    write_columns(other="low")
    assert run()[0] == {column("kept")}
