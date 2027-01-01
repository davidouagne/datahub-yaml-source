"""The allowed values of a structured property have its type (#362, REQ-408).

Seam: `YamlSource`, for what a run emits and reports."""

import json
from pathlib import Path
from typing import Any

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

TEXT_TYPES = ["string", "rich_text", "urn"]
URN = "urn:li:structuredProperty:p"


def _definition(value_type: str, *values: str) -> str:
    items = "".join(f"  - value: {value}\n" for value in values)
    return (
        f"kind: STRUCTURED_PROPERTY\nqualifiedName: p\nvalueType: {value_type}\n"
        f"allowedValues:\n{items}"
    )


def _source(tmp_path: Path, text: str, *, strict: bool = False) -> YamlSource:
    (tmp_path / "a.yml").write_text(text)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _run(tmp_path: Path, text: str) -> tuple[dict[tuple[str, str], Any], list[str]]:
    """The aspects that a normal run emits, by URN and name, and its problems."""
    source = _source(tmp_path, text)
    emitted = {
        (wu.get_urn(), wu.metadata.aspectName): json.loads(wu.metadata.to_obj()["aspect"]["value"])
        for wu in source.get_workunits()
    }
    return emitted, source.report.document_problems


def _allowed(tmp_path: Path, value_type: str, written: str) -> list[Any] | None:
    """What is emitted for the only allowed value; None if the definition is refused."""
    emitted, problems = _run(tmp_path, _definition(value_type, written))
    definition = emitted.get((URN, "propertyDefinition"))
    assert (definition is None) == (len(problems) == 1)
    return definition and [v["value"] for v in definition["allowedValues"]]


@pytest.mark.parametrize("value_type", TEXT_TYPES)
@pytest.mark.parametrize(
    ("written", "emitted"),
    [("abc", "abc"), ("'5'", "5"), ("'yes'", "yes"), ("2026-01-31", "2026-01-31"), ("''", "")],
)
def test_a_text_property_accepts_text_and_dates(
    tmp_path: Path, value_type: str, written: str, emitted: str
):
    assert _allowed(tmp_path, value_type, written) == [{"string": emitted}]


@pytest.mark.parametrize("written", ["2026-01-31", "'2026-01-31'"])
def test_a_date_property_accepts_days(tmp_path: Path, written: str):
    assert _allowed(tmp_path, "date", written) == [{"string": "2026-01-31"}]


@pytest.mark.parametrize(("written", "emitted"), [("5", 5), ("-1.5", -1.5), ("1.10", 1.1)])
def test_a_number_property_accepts_numbers(tmp_path: Path, written: str, emitted: float):
    assert _allowed(tmp_path, "number", written) == [{"double": emitted}]


def _failures(problems: list[str]) -> list[str]:
    """Without the unknown fields: the keys of a mapping given as a value are some."""
    return [p for p in problems if "unexpected field(s)" not in p]


NEITHER = {
    "yes": "a boolean",
    "true": "a boolean",
    "": "empty",
    "2026-01-31T10:00:00Z": "a date with a time",
    "[a, b]": "a list",
    "{a: b}": "a mapping",
    "!!binary aGk=": "neither text nor a number",
}


@pytest.mark.parametrize("value_type", TEXT_TYPES)
@pytest.mark.parametrize(
    ("written", "found"),
    [
        ("5", "the number 5"),
        ("1.10", "the number 1.1"),
        (".nan", "nan, which DataHub rejects"),
        *NEITHER.items(),
    ],
)
def test_a_text_property_refuses_anything_else(
    tmp_path: Path, value_type: str, written: str, found: str
):
    emitted, problems = _run(tmp_path, _definition(value_type, written))

    [problem] = _failures(problems)

    assert (URN, "propertyDefinition") not in emitted
    assert problem.startswith(
        f"STRUCTURED_PROPERTY 'p': 'p' is a {value_type}, but allowedValues[0].value is {found}: "
    )


@pytest.mark.parametrize(
    ("written", "found"),
    [
        ("abc", "the text 'abc'"),
        ("'5'", "the text '5'"),
        ("2026-01-31", "a date"),
        *NEITHER.items(),
    ],
)
def test_a_number_property_refuses_anything_else(tmp_path: Path, written: str, found: str):
    emitted, problems = _run(tmp_path, _definition("number", written))

    [problem] = _failures(problems)

    assert (URN, "propertyDefinition") not in emitted
    assert problem == (
        f"STRUCTURED_PROPERTY 'p': 'p' is a number, but allowedValues[0].value is {found}: "
        "write a number, without quotes"
    )


@pytest.mark.parametrize(
    ("written", "found"),
    [
        ("5", "the number 5"),
        ("soon", "the text 'soon'"),
        ("'2026-02-30'", "the text '2026-02-30'"),
        ("'2026-01-31T10:00:00Z'", "the text '2026-01-31T10:00:00Z'"),
        *NEITHER.items(),
    ],
)
def test_a_date_property_refuses_anything_but_days(tmp_path: Path, written: str, found: str):
    emitted, problems = _run(tmp_path, _definition("date", written))

    [problem] = _failures(problems)

    assert (URN, "propertyDefinition") not in emitted
    assert problem == (
        f"STRUCTURED_PROPERTY 'p': 'p' is a date, but allowedValues[0].value is {found}: "
        "write it as YYYY-MM-DD"
    )


def test_the_numbers_that_datahub_rejects_are_listed_too(tmp_path: Path):
    emitted, problems = _run(tmp_path, _definition("number", "a", ".nan", "1", "-.inf"))

    assert (URN, "propertyDefinition") not in emitted
    assert problems == [
        "STRUCTURED_PROPERTY 'p': 'p' is a number, but allowedValues[0].value is the text 'a', "
        "allowedValues[1].value is nan, which DataHub rejects and allowedValues[3].value is "
        "-inf, which DataHub rejects: write numbers, without quotes"
    ]


def test_one_error_lists_every_wrong_value(tmp_path: Path):
    _, problems = _run(tmp_path, _definition("string", "5", "a", "no"))

    assert problems == [
        "STRUCTURED_PROPERTY 'p': 'p' is a string, but allowedValues[0].value is the number 5 "
        "and allowedValues[2].value is a boolean: quote them"
    ]


def test_over_ten_wrong_values_the_error_gives_ten_and_the_total(tmp_path: Path):
    _, [problem] = _run(tmp_path, _definition("string", *map(str, range(12))))

    assert "allowedValues[9].value is the number 9" in problem
    assert "allowedValues[10]" not in problem
    assert problem.endswith("(the first 10 of 12): quote them")


def test_a_list_cannot_be_quoted(tmp_path: Path):
    _, [problem] = _run(tmp_path, _definition("string", "[a]", "5"))

    assert problem.endswith("and allowedValues[1].value is the number 5: write text, in quotes")


@pytest.mark.parametrize("value_type", ["string", "number"])
def test_a_number_too_long_to_show_does_not_stop_the_run(tmp_path: Path, value_type: str):
    text = _definition(value_type, f"0x{'F' * 6000}")

    emitted, problems = _run(tmp_path, f"{text}---\nkind: TAG\nname: ok\n")

    assert ("urn:li:tag:ok", "tagProperties") in emitted
    assert (URN, "propertyDefinition") not in emitted
    refused = any("allowedValues[0].value is a number too long to show" in p for p in problems)
    assert refused == (value_type == "string")  # The other one can't be serialized.


def test_what_uses_a_refused_property_is_emitted_without_another_report(tmp_path: Path):
    dataset = "kind: DATASET\nplatform: postgres\nname: t\nstructuredProperties: {p: a}\n"

    emitted, problems = _run(tmp_path, f"{dataset}---\n{_definition('string', '5')}")

    urn = "urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)"
    assert (urn, "structuredProperties") in emitted
    assert len(problems) == 1


@pytest.mark.parametrize(("value_type", "reports"), [("string", 2), ("number", 1)])
def test_a_number_in_another_base_is_reported_too(tmp_path: Path, value_type: str, reports: int):
    _, problems = _run(tmp_path, _definition(value_type, "010"))

    assert len(problems) == reports
    assert "'allowedValues[0].value: 010' is read as the number 8" in problems[0]


def test_a_strict_run_fails_before_anything_is_emitted(tmp_path: Path):
    text = f"kind: TAG\nname: t\n---\n{_definition('string', '5')}"
    emitted = []

    with pytest.raises(ConfigurationError, match=r"allowedValues\[0\]\.value is the number 5"):
        for wu in _source(tmp_path, text, strict=True).get_workunits():
            emitted.append(wu)

    assert emitted == []
