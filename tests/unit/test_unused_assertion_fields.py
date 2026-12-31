"""A field that the type of an assertion doesn't use is a Document problem (#356)."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from generated_documents import InMemoryFiles

from datahub_yaml_source.builders.assertion import build_assertion
from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import FileScanned, LoadingFinding, UnusedFields
from datahub_yaml_source.models import AssertionAssertionDoc, AssertionDoc
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.urns import ReferenceIndex
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig
from datahub_yaml_source.yaml_source_report import YamlSourceReport

ENTITY = "urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)"


def _source(tmp_path: Path, assertion: str, *, strict: bool = False) -> YamlSource:
    (tmp_path / "a.yml").write_text(
        f'kind: ASSERTION\nid: a\nassertion: {{entityUrn: "{ENTITY}", {assertion}}}\n'
    )
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _run(tmp_path: Path, assertion: str) -> tuple[list[object], list[str]]:
    """The aspects that a run emits for one assertion, and its Document problems."""
    source = _source(tmp_path, assertion)
    aspects = [wu.metadata.aspect.to_obj() for wu in source.get_workunits_internal()]
    return aspects, source.report.document_problems


VOLUME = "type: VOLUME, value: 1"
VOLUME_WITH_OTHERS = f'{VOLUME}, statement: SELECT 1, fieldPath: id, cron: "0 8 * * *"'


def test_the_fields_of_another_type_are_reported_and_the_assertion_still_emitted(tmp_path: Path):
    expected, _ = _run(tmp_path, VOLUME)
    aspects, problems = _run(tmp_path, VOLUME_WITH_OTHERS)

    assert aspects == expected != []
    [problem] = problems
    assert "a VOLUME assertion" in problem
    assert "['assertion.cron', 'assertion.fieldPath', 'assertion.statement']" in problem


def test_a_strict_run_fails_on_them_before_anything_is_emitted(tmp_path: Path):
    emitted = []

    with pytest.raises(ConfigurationError, match=r"assertion\.statement"):
        for workunit in _source(tmp_path, VOLUME_WITH_OTHERS, strict=True).get_workunits():
            emitted.append(workunit)

    assert emitted == []


@pytest.mark.parametrize(
    ("assertion", "used_by", "unused"),
    [
        # The subtype is named even if not set: its default is what surprises.
        ("type: FIELD, fieldPath: a, metric: MEAN", "fieldType FIELD_VALUES", "metric"),
        (
            "type: FIELD, fieldPath: a, operator: IS_TRUE, value: 18",
            "fieldType FIELD_VALUES and operator IS_TRUE",
            "value",
        ),
        (
            "type: FIELD, fieldPath: a, fieldType: FIELD_METRIC, metricValue: 1, excludeNulls: true",
            "fieldType FIELD_METRIC",
            "excludeNulls",
        ),
        (f"{VOLUME}, changeType: ABSOLUTE", "volumeType ROW_COUNT_TOTAL", "changeType"),
        (
            'type: FRESHNESS, cron: "0 8 * * *", fixedInterval: {unit: DAY}',
            "scheduleType CRON",
            "fixedInterval",
        ),
        (
            "type: FRESHNESS, scheduleType: SINCE_THE_LAST_CHECK, timezone: UTC",
            "scheduleType SINCE_THE_LAST_CHECK",
            "timezone",
        ),
        (f"{VOLUME}, cron: ", "a VOLUME assertion", "cron"),  # Empty, but written.
    ],
)
def test_the_subtype_decides_too(tmp_path: Path, assertion: str, used_by: str, unused: str):
    aspects, problems = _run(tmp_path, assertion)

    assert aspects != []
    [problem] = problems
    assert used_by in problem
    assert problem.endswith(f": ['assertion.{unused}']")


def test_an_incomplete_schedule_has_its_unused_field_reported_too(tmp_path: Path):
    aspects, problems = _run(
        tmp_path, 'type: FRESHNESS, scheduleType: FIXED_INTERVAL, cron: "0 8 * * *"'
    )

    assert aspects == []
    [unused, incomplete] = problems
    assert unused.endswith("scheduleType FIXED_INTERVAL: ['assertion.cron']")
    assert "missing 'fixedInterval'" in incomplete


def test_a_misspelled_field_is_reported_apart(tmp_path: Path):
    _, problems = _run(tmp_path, f"{VOLUME}, statment: SELECT 1, statement: SELECT 1")

    [unknown, unused] = problems
    assert "unexpected field(s): ['assertion.statment']" in unknown
    assert unused.endswith(": ['assertion.statement']")


# Two values for each field, so that changing it shows whether the builder uses it.
VALUES: dict[str, tuple[Any, Any]] = {
    "freshnessType": ("DATASET_CHANGE", "DATA_JOB_RUN"),
    "scheduleType": ("CRON", "SINCE_THE_LAST_CHECK"),
    "cron": ("0 8 * * *", "0 9 * * *"),
    "timezone": ("UTC", "Europe/Paris"),
    "fixedInterval": ({"unit": "DAY"}, {"unit": "HOUR"}),
    "volumeType": ("ROW_COUNT_TOTAL", "ROW_COUNT_CHANGE"),
    "sqlType": ("METRIC", "METRIC_CHANGE"),
    "statement": ("SELECT 1", "SELECT 2"),
    "operator": ("EQUAL_TO", "NOT_EQUAL_TO"),
    "value": (1, 2),
    "changeType": ("ABSOLUTE", "PERCENTAGE"),
    "fieldType": ("FIELD_VALUES", "FIELD_METRIC"),
    "fieldPath": ("a", "b"),
    "dataType": ("STRING", "NUMBER"),
    "nativeDataType": ("text", "int"),
    "metric": ("MIN", "MAX"),
    "metricOperator": ("EQUAL_TO", "NOT_EQUAL_TO"),
    "metricValue": (1, 2),
    "excludeNulls": (True, False),
    "schemaFields": ([{"path": "a"}], [{"path": "b"}]),
    "compatibility": ("EXACT_MATCH", "SUPERSET"),
    "customType": ("a", "b"),
    "logic": ("a", "b"),
}
# The first of each type has no subtype set, so it is the default one.
EVERY_SUBTYPE: list[dict[str, Any]] = [
    {"type": "FRESHNESS", "scheduleType": None},
    {"type": "FRESHNESS", "scheduleType": "CRON"},
    {"type": "FRESHNESS", "scheduleType": "FIXED_INTERVAL"},
    {"type": "FRESHNESS", "scheduleType": "SINCE_THE_LAST_CHECK"},
    {"type": "VOLUME", "volumeType": None},
    {"type": "VOLUME", "volumeType": "ROW_COUNT_TOTAL"},
    {"type": "VOLUME", "volumeType": "ROW_COUNT_CHANGE"},
    {"type": "SQL", "sqlType": None},
    {"type": "SQL", "sqlType": "METRIC"},
    {"type": "SQL", "sqlType": "METRIC_CHANGE"},
    {"type": "FIELD", "fieldType": None},
    {"type": "FIELD", "fieldType": "FIELD_VALUES"},
    {"type": "FIELD", "fieldType": "FIELD_METRIC"},
    {"type": "DATA_SCHEMA"},
    {"type": "CUSTOM"},
    # The operator decides whether the value is used: one of each sort, and the default one.
    *(
        {**shape, operator_key: operator, value_key: value}
        for shape, operator_key, value_key in [
            ({"type": "SQL"}, "operator", "value"),
            ({"type": "VOLUME"}, "operator", "value"),
            ({"type": "VOLUME", "volumeType": "ROW_COUNT_CHANGE"}, "operator", "value"),
            ({"type": "FIELD"}, "operator", "value"),
            ({"type": "FIELD", "fieldType": "FIELD_METRIC"}, "metricOperator", "metricValue"),
        ]
        for operator, value in [
            (None, 3),
            ("GREATER_THAN", 3),
            ("NOT_NULL", 3),
            ("BETWEEN", [3, 5]),
            ("IN", [3]),
        ]
    ),
]


def _with_every_field(subtype: dict[str, Any]) -> dict[str, Any]:
    first_values = {field: values[0] for field, values in VALUES.items()}
    return {"entityUrn": ENTITY, **first_values, **subtype}


def _emitted(assertion: dict[str, Any]) -> list[object] | None:
    """None if the builder refuses the assertion."""
    doc = AssertionDoc.model_validate({"kind": "ASSERTION", "id": "a", "assertion": assertion})
    workunits = build_assertion(doc, ReferenceIndex(ParsedRepository()), YamlSourceReport())
    try:
        return [wu.metadata.aspect.to_obj() for wu in workunits]
    except ValueError:
        return None


def _emitted_fields(subtype: dict[str, Any]) -> set[str]:
    """The fields that change what the builder emits when their value changes."""
    assertion = _with_every_field(subtype)
    before = _emitted(assertion)
    assert before is not None
    return {
        field
        for field, values in VALUES.items()
        if any(_emitted({**assertion, field: value}) != before for value in values)
    }


def _findings(assertion: dict[str, Any]) -> list[LoadingFinding]:
    text = yaml.safe_dump({"kind": "ASSERTION", "id": "a", "assertion": assertion})
    findings: list[LoadingFinding] = []
    load_repository([InMemoryFiles([("a.yml", text.encode())])], findings.append)
    return [finding for finding in findings if not isinstance(finding, FileScanned)]


@pytest.mark.parametrize("subtype", EVERY_SUBTYPE, ids=lambda s: "-".join(map(str, s.values())))
def test_what_is_reported_is_what_the_builder_does_not_emit(subtype: dict[str, Any]):
    emitted = _emitted_fields(subtype)
    assertion = _with_every_field(subtype)

    [finding] = _findings(assertion)
    assert isinstance(finding, UnusedFields)
    assert set(finding.paths) == {f"assertion.{field}" for field in VALUES.keys() - emitted}

    only_used = {k: v for k, v in assertion.items() if k in emitted | {"type", "entityUrn"}}
    assert _findings(only_used) == []


def test_every_field_is_used_by_a_type():
    # A field added to the model needs its two values above.
    assert AssertionAssertionDoc.model_fields.keys() == VALUES.keys() | {"type", "entityUrn"}
    assert set().union(*map(_emitted_fields, EVERY_SUBTYPE)) == VALUES.keys()
