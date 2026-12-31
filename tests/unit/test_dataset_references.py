"""Columns a declared dataset doesn't have, and foreign keys to an undeclared one (#240)."""

import json
from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

UNKNOWN_COLUMN = "Unknown column of a declared dataset"
UNDECLARED_ENTITY = "Reference to an undeclared entity"

PATIENT_URN = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.patient,PROD)"

# Declared with a schema: the target of the references below.
PATIENT = """\
kind: DATASET
name: db.patient
platform: postgres
schema:
  fields:
    - {fieldPath: id, type: string}
    - {fieldPath: birth_date, type: date}
"""

VISIT = """\
kind: DATASET
name: db.visit
platform: postgres
schema:
  fields:
    - {fieldPath: patient_id, type: string}
"""


def _source(tmp_path: Path, *documents: str, strict: bool = False) -> YamlSource:
    """A source over a tree holding each document in its own file."""
    for i, document in enumerate(documents):
        (tmp_path / f"{i}.yml").write_text(document)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _run(tmp_path: Path, *documents: str) -> tuple[list[tuple[str, str]], str]:
    """The (title, context) of each warning, and everything emitted as JSON."""
    source = _source(tmp_path, *documents)
    emitted = json.dumps([wu.metadata.to_obj() for wu in source.get_workunits_internal()])
    warnings = [
        (warning.title, context)
        for warning in source.get_report().warnings
        for context in warning.context
    ]
    return warnings, emitted


def _lineage(*links: tuple[str, str]) -> str:
    """`fineGrainedLineages` entries from db.patient's columns to db.visit's."""
    return "\n".join(
        f"""\
    - upstream: {{platform: postgres, name: db.patient, fieldPath: "{upstream}"}}
      downstream: {{platform: postgres, name: db.visit, fieldPath: "{downstream}"}}"""
        for upstream, downstream in links
    )


def _visit_with_lineage(*links: tuple[str, str]) -> str:
    return f"""{VISIT}\
upstreamLineage:
  upstreams:
    - dataset: {{platform: postgres, name: db.patient}}
  fineGrainedLineages:
{_lineage(*links)}
"""


def test_an_unknown_column_in_dataset_lineage_warns_and_is_emitted(tmp_path: Path):
    warnings, emitted = _run(tmp_path, PATIENT, _visit_with_lineage(("renamed", "patient_id")))

    assert warnings == [
        (
            UNKNOWN_COLUMN,
            f"DATASET 'db.visit' names column(s) 'renamed' not declared on {PATIENT_URN}",
        )
    ]
    assert f"urn:li:schemaField:({PATIENT_URN},renamed)" in emitted


JOB = f"""\
kind: DATA_JOB
jobId: load_visits
name: Load visits
dataFlow: {{orchestrator: airflow, flowId: daily, cluster: PROD}}
fineGrainedLineages:
{_lineage(("renamed", "patient_id"))}
"""

FOREIGN_KEY = f"""{VISIT}\
  foreignKeys:
    - name: fk_patient
      sourceFields: [{{platform: postgres, name: db.visit, fieldPath: patient_id}}]
      foreignDataset: {{platform: postgres, name: db.patient}}
      foreignFields: [{{platform: postgres, name: db.patient, fieldPath: renamed}}]
"""

QUERY = """\
kind: QUERY
id: births
statement: SELECT renamed FROM db.patient
subjects:
  - {platform: postgres, name: db.patient}
  - {platform: postgres, name: db.patient, fieldPath: renamed}
"""

ASSERTION = f"""\
kind: ASSERTION
id: not_null
assertion:
  type: FIELD
  entityUrn: "{PATIENT_URN}"
  fieldPath: renamed
"""

PROFILE = """\
aspectName: DATASET_PROFILE
dataset: {platform: postgres, name: db.patient}
timestampMillis: 1700000000000
fieldProfiles:
  - {fieldPath: id, nullCount: 0}
  - {fieldPath: renamed, nullCount: 0}
"""

USAGE = """\
aspectName: DATASET_USAGE_STATISTICS
dataset: {platform: postgres, name: db.patient}
timestampMillis: 1700000000000
fieldCounts:
  - {fieldPath: id, count: 3}
  - {fieldPath: renamed, count: 1}
"""


@pytest.mark.parametrize(
    ("document", "name"),
    [
        (JOB, "DATA_JOB 'load_visits'"),
        (FOREIGN_KEY, "DATASET 'db.visit'"),
        (QUERY, "QUERY 'births'"),
        (ASSERTION, "ASSERTION 'not_null'"),
        (PROFILE, "RAW_ASPECT 'DATASET_PROFILE'"),
        (USAGE, "RAW_ASPECT 'DATASET_USAGE_STATISTICS'"),
    ],
    ids=["job lineage", "foreign key", "query", "assertion", "profile", "usage"],
)
def test_an_unknown_column_warns_and_is_emitted(tmp_path: Path, document: str, name: str):
    warnings, emitted = _run(tmp_path, PATIENT, document)

    assert warnings == [
        (UNKNOWN_COLUMN, f"{name} names column(s) 'renamed' not declared on {PATIENT_URN}")
    ]
    assert "renamed" in emitted


def test_the_source_column_of_a_foreign_key_is_checked(tmp_path: Path):
    document = FOREIGN_KEY.replace("fieldPath: patient_id}]", "fieldPath: gone}]").replace(
        "renamed", "id"
    )

    [(title, context)], _ = _run(tmp_path, PATIENT, document)

    assert title == UNKNOWN_COLUMN
    assert "'gone' not declared on" in context
    assert "db.visit,PROD" in context


def test_the_missing_columns_of_one_dataset_are_one_entry(tmp_path: Path):
    lineage = _visit_with_lineage(
        ("a", "patient_id"), ("id", "patient_id"), ("b", "gone"), ("a", "patient_id")
    )

    warnings, _ = _run(tmp_path, PATIENT, lineage)

    assert [context for _, context in warnings] == [
        f"DATASET 'db.visit' names column(s) 'a', 'b' not declared on {PATIENT_URN}",
        "DATASET 'db.visit' names column(s) 'gone' not declared on "
        "urn:li:dataset:(urn:li:dataPlatform:postgres,db.visit,PROD)",
    ]


@pytest.mark.parametrize(
    "target",
    ["", "kind: DATASET\nname: db.patient\nplatform: postgres\n"],
    ids=["undeclared", "declared without a schema"],
)
@pytest.mark.parametrize("document", [_visit_with_lineage(("x", "patient_id")), QUERY, PROFILE])
def test_the_columns_of_a_dataset_without_a_known_schema_are_not_checked(
    tmp_path: Path, target: str, document: str
):
    warnings, _ = _run(tmp_path, target, document)

    assert warnings == []


@pytest.mark.parametrize(
    "path", ["performed.ofType(dateTime)", "name.given", "[version=2.0].[type=string].id"]
)
def test_a_field_path_declared_with_the_same_text_is_known(tmp_path: Path, path: str):
    patient = PATIENT + f'    - {{fieldPath: "{path}", type: string}}\n'

    warnings, _ = _run(tmp_path, patient, _visit_with_lineage((path, "patient_id")))

    assert warnings == []


FOREIGN_KEY_TO_ID = FOREIGN_KEY.replace("renamed", "id")


def test_a_foreign_key_to_an_undeclared_dataset_warns_and_is_emitted(tmp_path: Path):
    warnings, emitted = _run(tmp_path, FOREIGN_KEY_TO_ID)

    assert warnings == [
        (
            UNDECLARED_ENTITY,
            "DATASET 'db.visit' foreign key 'fk_patient' references an undeclared dataset "
            f"{PATIENT_URN}",
        )
    ]
    # The aspect is itself a JSON string within the work unit.
    assert f'foreignDataset\\": \\"{PATIENT_URN}' in emitted


def test_a_foreign_key_to_a_dataset_of_another_file_is_accepted(tmp_path: Path):
    warnings, _ = _run(tmp_path, FOREIGN_KEY_TO_ID, PATIENT)

    assert warnings == []


def test_a_foreign_key_to_its_own_dataset_is_accepted(tmp_path: Path):
    document = f"""{VISIT}\
    - {{fieldPath: previous_id, type: string}}
  foreignKeys:
    - name: fk_previous
      sourceFields: [{{platform: postgres, name: db.visit, fieldPath: previous_id}}]
      foreignDataset: {{platform: postgres, name: db.visit}}
      foreignFields: [{{platform: postgres, name: db.visit, fieldPath: patient_id}}]
"""

    warnings, _ = _run(tmp_path, document)

    assert warnings == []


def test_an_undeclared_data_product_asset_is_not_reported(tmp_path: Path):
    product = f'kind: DATA_PRODUCT\nid: p\nname: P\nassets: ["{PATIENT_URN}"]\n'

    warnings, _ = _run(tmp_path, product)

    assert warnings == []


def test_a_strict_run_lists_both_problems_and_emits_nothing(tmp_path: Path):
    job = JOB.replace("patient_id", "gone")
    source = _source(tmp_path, job, FOREIGN_KEY_TO_ID, strict=True)
    emitted = []

    with pytest.raises(ConfigurationError) as raised:
        for wu in source.get_workunits_internal():
            emitted.append(wu)

    assert "names column(s) 'gone'" in str(raised.value)
    assert "foreign key 'fk_patient' references an undeclared dataset" in str(raised.value)
    assert emitted == []


def test_a_custom_assertion_on_an_unknown_column_warns(tmp_path: Path):
    warnings, emitted = _run(tmp_path, PATIENT, ASSERTION.replace("FIELD", "CUSTOM"))

    assert [title for title, _ in warnings] == [UNKNOWN_COLUMN]
    assert f"urn:li:schemaField:({PATIENT_URN},renamed)" in emitted


def test_an_assertion_type_that_has_no_column_ignores_its_field_path(tmp_path: Path):
    volume = ASSERTION.replace("FIELD", "VOLUME") + "  value: 1\n"

    warnings, emitted = _run(tmp_path, PATIENT, volume)

    [(_, context)] = warnings  # The field itself, not its column.
    assert context.endswith(": ['assertion.fieldPath']")
    assert "renamed" not in emitted
