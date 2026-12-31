"""A column that a dataset declares more than once is a Document problem (#354).

Seam: `YamlSource.get_workunits` and its report. The work unit processors of DataHub are
part of it: one of them drops the repeated columns."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.metadata.schema_classes import (
    AssertionInfoClass,
    DeprecationClass,
    SchemaMetadataClass,
)

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

DATASET = "kind: DATASET\nplatform: postgres\nname: db.patient\nschema:\n  fields:\n"
REPEATED = (
    f"{DATASET}"
    "  - {fieldPath: a, type: string, description: first, deprecation: {note: first}}\n"
    "  - {fieldPath: b, type: string}\n"
    "  - {fieldPath: a, type: number, description: second, deprecation: {note: second}}\n"
    "  - {fieldPath: c, type: string}\n"
    "  - {fieldPath: c, type: string}\n"
    "  - {fieldPath: c, type: string}\n"
)


def _source(tmp_path: Path, document: str, *, strict: bool = False) -> YamlSource:
    (tmp_path / "a.yml").write_text(document)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def test_repeated_columns_are_reported_in_one_entry(tmp_path: Path):
    source = _source(tmp_path, REPEATED)

    list(source.get_workunits())

    assert source.report.document_problems == [
        "DATASET 'db.patient' declares column(s) more than once: 'a' (2 times), 'c' (3 times)"
    ]
    assert [w.title for w in source.get_report().warnings] == [
        "Column declared more than once in a dataset"
    ]


def test_the_dataset_is_still_emitted_as_the_guide_says(tmp_path: Path):
    workunits = list(_source(tmp_path, REPEATED).get_workunits())

    [schema] = [s for wu in workunits if (s := wu.get_aspect_of_type(SchemaMetadataClass))]
    assert [(f.fieldPath, f.description) for f in schema.fields] == [
        ("a", "first"),
        ("b", None),
        ("c", None),
    ]
    # The metadata of the column itself: the last one sent wins on the server.
    notes = [d.note for wu in workunits if (d := wu.get_aspect_of_type(DeprecationClass))]
    assert notes == ["first", "second"]


def test_a_strict_run_fails_with_nothing_emitted(tmp_path: Path):
    emitted = []

    with pytest.raises(ConfigurationError, match=r"'db\.patient' .*'a' \(2 times\)"):
        for wu in _source(tmp_path, REPEATED, strict=True).get_workunits():
            emitted.append(wu)

    assert emitted == []


def test_paths_that_differ_only_by_case_are_two_columns(tmp_path: Path):
    columns = "  - {fieldPath: a, type: string}\n  - {fieldPath: A, type: string}\n"
    source = _source(tmp_path, DATASET + columns)

    list(source.get_workunits())

    assert source.report.document_problems == []


def test_a_semantic_model_that_repeats_a_column_fails_to_build(tmp_path: Path):
    source = _source(
        tmp_path,
        "kind: SEMANTIC_MODEL\nplatform: dbt\npath: p\nid: m\ndatasets:\n- alias: orders\n"
        "  schema:\n  - {fieldPath: a, type: INT}\n  - {fieldPath: a, type: BIGINT}\n",
    )

    list(source.get_workunits())

    [problem] = source.report.document_problems
    assert "p/m.orders" in problem
    assert "'a'" in problem


def test_an_assertion_keeps_every_column_it_expects(tmp_path: Path):
    source = _source(
        tmp_path,
        "kind: ASSERTION\nid: a\nassertion:\n  type: DATA_SCHEMA\n"
        "  entityUrn: urn:li:dataset:(urn:li:dataPlatform:postgres,db.patient,PROD)\n"
        "  schemaFields:\n  - {path: a, type: string}\n  - {path: a, type: number}\n",
    )

    workunits = list(source.get_workunits())

    [info] = [i for wu in workunits if (i := wu.get_aspect_of_type(AssertionInfoClass))]
    assert info.schemaAssertion is not None
    assert [f.nativeDataType for f in info.schemaAssertion.schema.fields] == ["string", "number"]
    assert source.report.document_problems == []
