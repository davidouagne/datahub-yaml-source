"""The parameters of an assertion follow from its operator (#358)."""

import json
from pathlib import Path
from typing import Any

import pytest
from datahub.ingestion.api.common import PipelineContext
from datahub.metadata.schema_classes import AssertionInfoClass

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

ENTITY = "urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)"

# The shapes that compare a value: what to write, with the fields of the operator and value.
VALUES = "type: FIELD, fieldPath: a, operator: {}, value: {}"
METRIC = (
    "type: FIELD, fieldPath: a, fieldType: FIELD_METRIC, metric: MAX, "
    "metricOperator: {}, metricValue: {}"
)
SQL = "type: SQL, statement: SELECT 1, operator: {}, value: {}"
VOLUME = "type: VOLUME, operator: {}, value: {}"
NUMERIC = {"metric": METRIC, "sql": SQL, "volume": VOLUME}
EVERY_SHAPE = {"values": VALUES, **NUMERIC}

every_shape = pytest.mark.parametrize("shape", EVERY_SHAPE.values(), ids=EVERY_SHAPE)
every_numeric_shape = pytest.mark.parametrize("shape", NUMERIC.values(), ids=NUMERIC)


def _run(tmp_path: Path, assertion: str) -> tuple[list[dict[str, Any] | None], list[str]]:
    """The parameters that a run emits for one assertion, and its Document problems."""
    (tmp_path / "a.yml").write_text(
        f'kind: ASSERTION\nid: a\nassertion: {{entityUrn: "{ENTITY}", {assertion}}}\n',
        encoding="utf-8",
    )
    source = YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=False
        ),
        PipelineContext(run_id="t"),
    )
    emitted = []
    for workunit in source.get_workunits():
        if info := workunit.get_aspect_of_type(AssertionInfoClass):
            field = info.fieldAssertion
            compared = (
                info.sqlAssertion
                or (info.volumeAssertion and info.volumeAssertion.rowCountTotal)
                or (field and (field.fieldValuesAssertion or field.fieldMetricAssertion))
            )
            assert compared
            parameters = compared.parameters
            emitted.append(None if parameters is None else parameters.to_obj())
    return emitted, source.report.document_problems


def _parameter(value: str, of_type: str) -> dict[str, str]:
    return {"value": value, "type": of_type}


@pytest.mark.parametrize(
    ("written", "value", "of_type"),
    [
        ("18", "18", "NUMBER"),
        ("1.5", "1.5", "NUMBER"),
        ('"18"', "18", "STRING"),
        ("abc", "abc", "STRING"),
        ('""', "", "STRING"),
        ("2026-01-31", "2026-01-31", "STRING"),
        ("2026-01-31T08:00:00", "2026-01-31T08:00:00", "STRING"),
        ('"nan"', "nan", "STRING"),
    ],
)
def test_a_column_is_compared_with_a_number_or_a_text(
    tmp_path: Path, written: str, value: str, of_type: str
):
    emitted, problems = _run(tmp_path, VALUES.format("EQUAL_TO", written))

    assert emitted == [{"value": _parameter(value, of_type)}]
    assert problems == []


@every_numeric_shape
@pytest.mark.parametrize(
    ("written", "value"), [("18", "18"), ("-1.5", "-1.5"), ("'1.0'", "1.0"), ("'1e3'", "1e3")]
)
def test_a_count_or_a_measure_is_compared_with_a_number(
    tmp_path: Path, shape: str, written: str, value: str
):
    emitted, problems = _run(tmp_path, shape.format("EQUAL_TO", written))

    assert emitted == [{"value": _parameter(value, "NUMBER")}]
    assert problems == []


@every_shape
@pytest.mark.parametrize("bounds", [(1, 5), (5, 5)])
def test_between_has_a_minimum_and_a_maximum(tmp_path: Path, shape: str, bounds: tuple[int, int]):
    emitted, problems = _run(tmp_path, shape.format("BETWEEN", list(bounds)))

    least, most = (_parameter(str(bound), "NUMBER") for bound in bounds)
    assert emitted == [{"minValue": least, "maxValue": most}]
    assert problems == []


def test_between_accepts_texts_and_dates_in_any_order(tmp_path: Path):
    emitted, problems = _run(tmp_path, VALUES.format("BETWEEN", "[b, 2026-01-31]"))

    assert emitted == [
        {"minValue": _parameter("b", "STRING"), "maxValue": _parameter("2026-01-31", "STRING")}
    ]
    assert problems == []


@pytest.mark.parametrize("operator", ["IN", "NOT_IN"])
def test_a_list_of_values_is_a_json_array_in_the_order_written(tmp_path: Path, operator: str):
    emitted, problems = _run(tmp_path, VALUES.format(operator, "[f, é, 2, '3', 2026-01-31]"))

    assert emitted == [{"value": _parameter('["f", "é", 2, "3", "2026-01-31"]', "LIST")}]
    assert problems == []


@every_numeric_shape
def test_a_list_of_numbers_has_only_json_numbers(tmp_path: Path, shape: str):
    emitted, _ = _run(tmp_path, shape.format("IN", "[3, '1.0', '+2', '.5']"))

    [parameters] = emitted
    assert parameters and parameters["value"]["type"] == "LIST"
    assert json.loads(parameters["value"]["value"]) == [3, 1.0, 2, 0.5]


NO_PARAMETERS = {"values": None, "metric": None, "sql": {}, "volume": {}}  # As the schemas need.


@pytest.mark.parametrize("operator", ['"NULL"', "NOT_NULL", "IS_TRUE", "IS_FALSE"])
@pytest.mark.parametrize("name", EVERY_SHAPE)
def test_an_operator_without_value_needs_none_and_reports_one(
    tmp_path: Path, name: str, operator: str
):
    shape, key = EVERY_SHAPE[name], "metricValue" if name == "metric" else "value"

    without = shape.format(operator, "").removesuffix(f", {key}: ")
    assert _run(tmp_path, without) == ([NO_PARAMETERS[name]], [])

    emitted, [problem] = _run(tmp_path, shape.format(operator, "3"))
    assert emitted == [NO_PARAMETERS[name]]
    assert problem.endswith(f"perator {operator.strip(chr(34))}: ['assertion.{key}']")


def test_the_default_operator_of_a_column_takes_no_value(tmp_path: Path):
    emitted, [problem] = _run(tmp_path, "type: FIELD, fieldPath: a, value: 18")

    assert emitted == [None]
    assert problem.endswith("fieldType FIELD_VALUES and operator NOT_NULL: ['assertion.value']")


WRONG_FOR_EVERY_SHAPE = [
    ("EQUAL_TO", "", "is missing"),
    ("EQUAL_TO", "[1]", "is a list"),
    ("EQUAL_TO", "yes", "has a boolean"),
    ("EQUAL_TO", ".nan", "has a number that isn't finite"),
    ("EQUAL_TO", "-.inf", "has a number that isn't finite"),
    ("BETWEEN", "", "is missing"),
    ("BETWEEN", "1", "isn't a list"),
    ("BETWEEN", "[1]", "is a list of 1"),
    ("BETWEEN", "[1, 2, 3]", "is a list of 3"),
    ("BETWEEN", "[1, [2]]", "has a list in its list"),
    ("BETWEEN", "[5, 1]", "has a minimum over its maximum"),
    ("IN", "", "is missing"),
    ("IN", "1", "isn't a list"),
    ("IN", "[]", "is an empty list"),
    ("IN", "[1, null]", "has an empty item"),
    ("NOT_IN", "[1, no]", "has a boolean"),
]
WRONG_FOR_NUMBERS = [
    ("EQUAL_TO", "many", "has something else than numbers"),
    ("EQUAL_TO", "2026-01-31", "has something else than numbers"),
    ("EQUAL_TO", '"nan"', "has something else than numbers"),
    ("EQUAL_TO", '"Infinity"', "has something else than numbers"),
    ("EQUAL_TO", '"1e999"', "has a number that isn't finite"),
    ("EQUAL_TO", '"1_000"', "has something else than numbers"),
    ("BETWEEN", "['10', '9']", "has a minimum over its maximum"),
    ("IN", "[1, many]", "has something else than numbers"),
]
EXPECTED = {
    "EQUAL_TO": "takes one ",
    "BETWEEN": "takes a list of two, the minimum then the maximum, each a ",
    "IN": "takes a list of at least one ",
    "NOT_IN": "takes a list of at least one ",
}


def _assert_refused(tmp_path: Path, shape: str, operator: str, value: str, why: str) -> None:
    emitted, [problem] = _run(tmp_path, shape.format(operator, value))

    assert emitted == []
    assert "assertion 'a': its " in problem
    assert f"' {why}" in problem
    accepted = "number, a text or a date." if shape == VALUES else "number."
    assert f"The operator {operator} {EXPECTED[operator]}{accepted}" in problem


def test_only_a_column_can_be_compared_with_a_quoted_boolean(tmp_path: Path):
    _, [column] = _run(tmp_path, VALUES.format("EQUAL_TO", "yes"))
    _, [count] = _run(tmp_path, VOLUME.format("EQUAL_TO", "yes"))

    assert "has a boolean (quote it, or use the operator IS_TRUE or IS_FALSE)" in column
    assert "IS_TRUE" not in count


@every_shape
@pytest.mark.parametrize(("operator", "value", "why"), WRONG_FOR_EVERY_SHAPE)
def test_a_value_that_does_not_suit_the_operator_fails_its_document(
    tmp_path: Path, shape: str, operator: str, value: str, why: str
):
    _assert_refused(tmp_path, shape, operator, value, why)


@every_shape
def test_a_mapping_is_refused_and_its_keys_are_unknown(tmp_path: Path, shape: str):
    emitted, [unknown, refused] = _run(tmp_path, shape.format("EQUAL_TO", "{a: 1}"))

    assert emitted == []
    assert "unexpected field(s)" in unknown
    assert "is a mapping" in refused


@every_numeric_shape
@pytest.mark.parametrize(("operator", "value", "why"), WRONG_FOR_NUMBERS)
def test_a_count_or_a_measure_accepts_only_numbers(
    tmp_path: Path, shape: str, operator: str, value: str, why: str
):
    _assert_refused(tmp_path, shape, operator, value, why)


@pytest.mark.parametrize(
    ("assertion", "operator"),
    [
        ("type: SQL, statement: SELECT 1", "GREATER_THAN"),
        ("type: VOLUME", "GREATER_THAN_OR_EQUAL_TO"),
        ("type: FIELD, fieldPath: a, fieldType: FIELD_METRIC", "EQUAL_TO"),
    ],
)
def test_a_default_operator_needs_its_value_too(tmp_path: Path, assertion: str, operator: str):
    emitted, [problem] = _run(tmp_path, assertion)

    assert emitted == []
    assert f"The operator {operator} takes one number." in problem
