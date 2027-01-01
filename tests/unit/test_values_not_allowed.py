"""A structured property value that its definition in the YAML doesn't allow is reported, and
not sent (#364, REQ-404, 405, 410 and 411).

Seam: `YamlSource`, for what a run emits and reports."""

import json
from pathlib import Path
from typing import Any

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

ENTITY = "urn:li:domain:d"
OTHER = "urn:li:domain:other"
DATASET = "urn:li:dataset:(urn:li:dataPlatform:p,n,PROD)"
COLUMN = f"urn:li:schemaField:({DATASET},id)"
OTHER_COLUMN = f"urn:li:schemaField:({DATASET},other)"
DOMAIN = "kind: DOMAIN\nid: d\nname: D\nstructuredProperties:\n"


def _definition(
    value_type: str = "string", *allowed: str, cardinality: str = "SINGLE", name: str = "x"
) -> str:
    text = (
        f"kind: STRUCTURED_PROPERTY\nqualifiedName: {name}\nvalueType: {value_type}\n"
        f"cardinality: {cardinality}\n"
    )
    return text + "".join(
        ["allowedValues:\n" if allowed else "", *(f"  - value: {value}\n" for value in allowed)]
    )


def _source(tmp_path: Path, *files: str, strict: bool = False) -> YamlSource:
    for i, text in enumerate(files):
        (tmp_path / f"{i}.yml").write_text(text)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _run(tmp_path: Path, *files: str) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """The aspects that a normal run emits, by URN then name, and its problems."""
    source = _source(tmp_path, *files)
    emitted: dict[str, dict[str, Any]] = {}
    for wu in source.get_workunits():
        aspect = json.loads(wu.metadata.to_obj()["aspect"]["value"])
        emitted.setdefault(wu.get_urn(), {})[wu.metadata.aspectName] = aspect
    return emitted, source.report.document_problems


def _values(emitted: dict[str, dict[str, Any]], urn: str = ENTITY) -> list[Any] | None:
    """The values of its structured properties; None if the aspect isn't emitted."""
    aspect = emitted[urn].get("structuredProperties")
    return aspect and [value for p in aspect["properties"] for value in p["values"]]


@pytest.mark.parametrize("order", [1, -1], ids=["after", "before"])
def test_a_value_that_is_not_allowed_is_reported_and_only_its_aspect_is_left_out(
    tmp_path: Path, order: int
):
    other = "kind: DOMAIN\nid: other\nname: O\nstructuredProperties: {x: low}\n"
    files = [f"{DOMAIN}  x: medium\n---\n{other}", _definition("string", "low", "high")]

    emitted, problems = _run(tmp_path, *files[::order])

    [problem] = problems
    assert problem.endswith(
        "kind=DOMAIN line 5: 'x: medium' isn't one of the allowed values of 'x': 'low', 'high'; "
        "not emitted: structuredProperties"
    )
    assert _values(emitted) is None
    assert emitted[ENTITY]["domainProperties"]["name"] == "D"
    assert _values(emitted, OTHER) == [{"string": "low"}]


def test_only_the_aspect_of_the_column_at_fault_is_left_out(tmp_path: Path):
    dataset = (
        "kind: DATASET\nplatform: p\nname: n\nstructuredProperties: {x: low}\nschema:\n  fields:\n"
        "    - {fieldPath: id, type: string, tags: [t], structuredProperties: {x: LOW}}\n"
        "    - {fieldPath: other, type: string, structuredProperties: {x: low}}\n"
        "---\nkind: TAG\nname: t\n"
    )

    emitted, [problem] = _run(tmp_path, dataset, _definition("string", "low"))

    assert "line 7: 'x: LOW' isn't one of" in problem
    assert problem.endswith("; not emitted: schema.fields[0].structuredProperties")
    assert _values(emitted, COLUMN) is None
    assert "globalTags" in emitted[COLUMN]
    assert _values(emitted, OTHER_COLUMN) == _values(emitted, DATASET) == [{"string": "low"}]


@pytest.mark.parametrize(
    ("value_type", "allowed", "written", "emitted"),
    [
        ("number", "5", "5.0", {"double": 5.0}),
        ("number", "5.0", "5", {"double": 5}),
        ("date", "2026-01-31", "'2026-01-31'", {"string": "2026-01-31"}),
        ("date", "'2026-01-31'", "2026-01-31", {"string": "2026-01-31"}),
        ("string", "low", "[low]", {"string": "low"}),
        ("string", "'5'", "'5'", {"string": "5"}),
    ],
)
def test_values_are_compared_as_emitted(
    tmp_path: Path, value_type: str, allowed: str, written: str, emitted: dict[str, Any]
):
    found, problems = _run(tmp_path, f"{DOMAIN}  x: {written}\n", _definition(value_type, allowed))

    assert problems == []
    assert _values(found) == [emitted]


@pytest.mark.parametrize(
    ("value_type", "allowed", "written", "message"),
    [
        ("string", "low", "Low", "'x: Low' isn't one of the allowed values of 'x': 'low'"),
        ("string", "'5'", "'5.0'", "'x: 5.0' isn't one of the allowed values of 'x': '5'"),
        ("number", "5", "6", "'x: 6' isn't one of the allowed values of 'x': 5"),
        # Only one report: this one says that YAML reads another number.
        ("number", "10", "010", "'x: 010', read as 8, isn't one of the allowed values of 'x': 10"),
        ("date", "2026-01-31", "2026-02-01", "'x: 2026-02-01' isn't one of the allowed values of"),
    ],
)
def test_the_message_gives_the_line_the_value_and_the_allowed_values(
    tmp_path: Path, value_type: str, allowed: str, written: str, message: str
):
    emitted, [problem] = _run(
        tmp_path, f"{DOMAIN}  x: {written}\n", _definition(value_type, allowed)
    )

    assert f"line 5: {message}" in problem
    assert _values(emitted) is None


@pytest.mark.parametrize(("count", "total"), [(10, ""), (12, " (the first 10 of 12)")])
def test_the_first_ten_allowed_values_are_shown_then_the_total(
    tmp_path: Path, count: int, total: str
):
    definition = _definition("number", *(str(i) for i in range(count)))

    _, [problem] = _run(tmp_path, f"{DOMAIN}  x: 99\n", definition)

    assert f"of 'x': 0, 1, 2, 3, 4, 5, 6, 7, 8, 9{total}; not emitted" in problem


@pytest.mark.parametrize(
    "written",
    ["x: [a, b]", "x: [a, a]", "{x: a, 'urn:li:structuredProperty:x': a}"],
    ids=["different", "same", "name-and-urn"],
)
def test_several_values_of_a_single_property_are_reported(tmp_path: Path, written: str):
    emitted, [problem] = _run(tmp_path, f"{DOMAIN}  {written}\n", _definition())

    assert problem.endswith(
        "line 5: 'x' has 2 values, but it is SINGLE: keep one, or declare it with "
        "'cardinality: MULTIPLE'; not emitted: structuredProperties"
    )
    assert _values(emitted) is None


def test_a_property_is_single_when_its_definition_does_not_say(tmp_path: Path):
    definition = "kind: STRUCTURED_PROPERTY\nqualifiedName: x\nvalueType: string\n"

    _, [problem] = _run(tmp_path, f"{DOMAIN}  x: [a, b]\n", definition)

    assert "'x' has 2 values" in problem


@pytest.mark.parametrize(
    ("written", "cardinality", "count"),
    [("[a]", "SINGLE", 1), ("[]", "SINGLE", 0), ("[a, a]", "MULTIPLE", 2)],
)
def test_as_many_values_as_the_property_may_have_are_emitted(
    tmp_path: Path, written: str, cardinality: str, count: int
):
    definition = _definition(cardinality=cardinality)

    emitted, problems = _run(tmp_path, f"{DOMAIN}  x: {written}\n", definition)

    assert problems == []
    assert _values(emitted) == [{"string": "a"}] * count


@pytest.mark.parametrize("written", ["5", "yes", "{a: b}"])
def test_a_value_of_the_wrong_type_gives_one_report(tmp_path: Path, written: str):
    emitted, [problem] = _run(tmp_path, f"{DOMAIN}  x: {written}\n", _definition("string", "low"))

    assert problem.count("line 5") == 1
    assert "allowed values" not in problem
    assert _values(emitted) is None


def test_an_undeclared_property_is_emitted_as_before(tmp_path: Path):
    emitted, [problem] = _run(tmp_path, f"{DOMAIN}  y: [low, 5]\n", _definition("string", "low"))

    assert "undeclared structuredProperty 'y'" in problem
    assert _values(emitted) == [{"string": "low"}, {"double": 5}]


def test_an_undeclared_property_is_left_out_with_a_declared_one_and_still_reported(tmp_path: Path):
    emitted, problems = _run(
        tmp_path, f"{DOMAIN}  y: a\n  x: medium\n", _definition("string", "low")
    )

    assert _values(emitted) is None
    assert sum("'x: medium'" in p for p in problems) == 1
    assert sum("undeclared structuredProperty 'y'" in p for p in problems) == 1


def test_an_empty_list_of_allowed_values_allows_any(tmp_path: Path):
    emitted, problems = _run(tmp_path, f"{DOMAIN}  x: a\n", f"{_definition()}allowedValues: []\n")

    assert problems == []
    assert _values(emitted) == [{"string": "a"}]


@pytest.mark.parametrize("written", ["medium", "[low, low]", "5"])
def test_nothing_is_compared_with_a_refused_definition(tmp_path: Path, written: str):
    emitted, [problem] = _run(
        tmp_path, f"{DOMAIN}  x: {written}\n", _definition("string", "low", "5")
    )

    assert "STRUCTURED_PROPERTY 'x'" in problem
    assert _values(emitted)


@pytest.mark.parametrize("written", ["medium", "[low, low]", "5"])
def test_a_strict_run_fails_with_nothing_emitted(tmp_path: Path, written: str):
    source = _source(
        tmp_path, f"{DOMAIN}  x: {written}\n", _definition("string", "low"), strict=True
    )
    emitted = []

    with pytest.raises(ConfigurationError, match="line 5"):
        for wu in source.get_workunits():
            emitted.append(wu)

    assert emitted == []


def test_a_name_written_in_base64_is_checked_too(tmp_path: Path):
    emitted, [problem] = _run(
        tmp_path, f"{DOMAIN}  !!binary eA==: medium\n", _definition("string", "low")
    )

    assert "line 5: 'x: medium' isn't one of the allowed values of 'x'" in problem
    assert _values(emitted) is None


def test_the_number_of_values_is_reported_apart_from_their_type(tmp_path: Path):
    _, [problem] = _run(tmp_path, f"{DOMAIN}  x: [a, 5]\n", _definition("string", "a"))

    assert problem.count("'x' has 2 values") == 1
    assert problem.count("but 'x' is a string") == 1
    assert "allowed values" not in problem
