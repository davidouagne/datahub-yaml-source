"""A column type the source doesn't know is a Document problem (#295, REQ-301 to 303).

Seam: `YamlSource.get_workunits_internal` and its report."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.metadata.schema_classes import (
    ArrayTypeClass,
    AssertionInfoClass,
    BooleanTypeClass,
    BytesTypeClass,
    DateTypeClass,
    EnumTypeClass,
    FixedTypeClass,
    MapTypeClass,
    NullTypeClass,
    NumberTypeClass,
    RecordTypeClass,
    SchemaFieldClass,
    SchemaMetadataClass,
    StringTypeClass,
    TimeTypeClass,
    UnionTypeClass,
)

from datahub_yaml_source.models import COLUMN_TYPES, SchemaFieldDoc, SchemaFieldSpecDoc
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

ACCEPTED = {
    "number": NumberTypeClass,
    "string": StringTypeClass,
    "boolean": BooleanTypeClass,
    "date": DateTypeClass,
    "time": TimeTypeClass,
    "bytes": BytesTypeClass,
    "record": RecordTypeClass,
    "array": ArrayTypeClass,
    "map": MapTypeClass,
    "union": UnionTypeClass,
    "enum": EnumTypeClass,
    "fixed": FixedTypeClass,
    "null": NullTypeClass,
}

DATASET = "kind: DATASET\nplatform: postgres\nname: db.patient\nschema:\n  fields:\n"
ASSERTION = (
    "kind: ASSERTION\nid: a\nassertion:\n  type: DATA_SCHEMA\n"
    "  entityUrn: urn:li:dataset:(urn:li:dataPlatform:postgres,db.patient,PROD)\n"
    "  schemaFields:\n"
)
# A document with columns -> how it names a column, and how the report names it.
DOCUMENTS = {
    "dataset": (DATASET, "fieldPath", "DATASET 'db.patient'"),
    "assertion": (ASSERTION, "path", "ASSERTION 'a'"),
}
every_document = pytest.mark.parametrize("document", DOCUMENTS)


def _source(tmp_path: Path, document: str, *types: str, strict: bool = False) -> YamlSource:
    """A source over one document, with a column c0, c1... of each type, written in quotes."""
    head, key, _ = DOCUMENTS[document]
    columns = "".join(f"    - {{{key}: c{i}, type: '{type_}'}}\n" for i, type_ in enumerate(types))
    (tmp_path / "a.yml").write_text(head + columns)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _emitted_columns(source: YamlSource) -> list[SchemaFieldClass]:
    for wu in source.get_workunits_internal():
        if schema := wu.get_aspect_of_type(SchemaMetadataClass):
            return schema.fields
        if (info := wu.get_aspect_of_type(AssertionInfoClass)) and info.schemaAssertion:
            return info.schemaAssertion.schema.fields
    raise AssertionError("no schema emitted")


@every_document
def test_unknown_types_are_reported_and_emitted_as_null(tmp_path: Path, document: str):
    source = _source(tmp_path, document, "varchar", "string", "int8")

    columns = _emitted_columns(source)

    assert [type(c.type.type) for c in columns] == [NullTypeClass, StringTypeClass, NullTypeClass]
    assert [c.nativeDataType for c in columns] == ["varchar", "string", "int8"]
    [problem] = source.report.document_problems
    assert problem.startswith(DOCUMENTS[document][2])
    assert "'c0' (varchar), 'c2' (int8)" in problem
    [warning] = source.get_report().warnings
    assert "nativeDataType" in warning.message


@every_document
def test_each_accepted_type_gives_its_class_in_any_case(tmp_path: Path, document: str):
    source = _source(tmp_path, document, *ACCEPTED, *(name.upper() for name in ACCEPTED))

    emitted = [type(column.type.type) for column in _emitted_columns(source)]

    assert emitted == [*ACCEPTED.values()] * 2
    assert source.report.document_problems == []


@every_document
def test_an_unknown_type_fails_a_strict_run_before_anything_is_emitted(
    tmp_path: Path, document: str
):
    emitted = []

    with pytest.raises(ConfigurationError, match=r"'c0' \(varchar\)"):
        for wu in _source(tmp_path, document, "varchar", strict=True).get_workunits():
            emitted.append(wu)

    assert emitted == []


def test_the_warning_and_the_reference_list_the_accepted_types(tmp_path: Path):
    assert set(COLUMN_TYPES) == set(ACCEPTED)
    source = _source(tmp_path, "dataset", "varchar")
    _emitted_columns(source)

    [warning] = source.get_report().warnings
    assert all(name in warning.message for name in ACCEPTED)
    for model in (SchemaFieldDoc, SchemaFieldSpecDoc):
        assert all(name in (model.model_fields["type"].description or "") for name in ACCEPTED)


def test_the_columns_of_an_assertion_that_ignores_them_are_not_checked(tmp_path: Path):
    document = ASSERTION.replace("DATA_SCHEMA", "CUSTOM")
    (tmp_path / "a.yml").write_text(f"{document}    - {{path: c, type: varchar}}\n")
    source = YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=False
        ),
        PipelineContext(run_id="t"),
    )

    assert list(source.get_workunits_internal())
    assert source.report.unknown_column_types == []
    [problem] = source.report.document_problems  # The field itself, not its columns.
    assert problem.endswith("not used by a CUSTOM assertion: ['assertion.schemaFields']")
