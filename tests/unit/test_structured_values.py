"""The values of structured properties are checked (#297, REQ-404 to 406).

Seams: `load_repository` for what is found, `YamlSource` for what a run does about it."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.metadata.schema_classes import StructuredPropertiesClass

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import (
    FileScanned,
    InvalidStructuredValues,
    LoadingFinding,
)
from datahub_yaml_source.path_entries import LocalPathEntry
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

DOMAIN = "kind: DOMAIN\nid: d\nname: D\nstructuredProperties:\n"


def _declared(value_type: str, name: str = "x") -> str:
    return (
        f"kind: STRUCTURED_PROPERTY\nqualifiedName: {name}\nvalueType: {value_type}\n"
        "cardinality: MULTIPLE\n"
    )


def _findings(tmp_path: Path, *files: str) -> list[LoadingFinding]:
    for i, text in enumerate(files):
        (tmp_path / f"{i}.yml").write_text(text)
    findings: list[LoadingFinding] = []
    load_repository([LocalPathEntry(str(tmp_path))], findings.append)
    return [f for f in findings if not isinstance(f, FileScanned)]


def _source(tmp_path: Path, text: str, *, strict: bool = False) -> YamlSource:
    (tmp_path / "a.yml").write_text(text)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _run(tmp_path: Path, text: str) -> tuple[list[object], list[str]]:
    """The structured property values that a normal run emits, and its problems, without
    the ones on undeclared properties."""
    source = _source(tmp_path, text)
    aspects = [wu.get_aspect_of_type(StructuredPropertiesClass) for wu in source.get_workunits()]
    values = [v for aspect in aspects if aspect for p in aspect.properties for v in p.values]
    problems = source.report.document_problems
    return values, [p for p in problems if "undeclared structuredProperty" not in p]


LEFT_OUT = "; not emitted: structuredProperties"

# Never valid: written value -> what is emitted if the property isn't declared, and what the message says.
NEVER_VALID = {
    "yes": (True, "'x: yes' is read as 'True': quote it"),
    "true": (True, "'x: true' is read as 'True': quote it"),
    "": ("None", "'x:' is read as 'None': quote it"),
    "~": ("None", "'x: ~' is read as 'None': quote it"),
    "{a: b}": (
        "{'a': 'b'}",
        "'x' is a list or a mapping, read as \"{'a': 'b'}\": write it as text",
    ),
}


@pytest.mark.parametrize("value_type", [None, "string"])
@pytest.mark.parametrize("written", NEVER_VALID)
def test_a_boolean_an_empty_value_or_a_mapping_is_reported(
    tmp_path: Path, written: str, value_type: str | None
):
    declaration = f"---\n{_declared(value_type)}" if value_type else ""
    emitted, message = NEVER_VALID[written]

    values, problems = _run(tmp_path, f"{DOMAIN}  x: {written}\n{declaration}")

    left_out = LEFT_OUT if value_type else ""
    assert values == ([] if value_type else [emitted])
    assert problems == [f"{tmp_path / 'a.yml'}: kind=DOMAIN line 5: {message}{left_out}"]


# (type, written) -> what the message says.
MISTYPED = {
    ("string", "1.10"): "'x: 1.10' is read as the number 1.1, but 'x' is a string: quote it",
    ("rich_text", "42"): "'x: 42' is read as the number 42, but 'x' is a rich_text: quote it",
    ("date", "2026"): "'x: 2026' is read as '2026', but 'x' is a date: write it as YYYY-MM-DD",
    ("urn", "1"): "'x: 1' is read as the number 1, but 'x' is a urn: quote it",
    ("number", "90 days"): (
        "'x: 90 days' is read as '90 days', but 'x' is a number: write a number, without quotes"
    ),
    ("number", "'90'"): (
        "'x: 90' is read as '90', but 'x' is a number: write a number, without quotes"
    ),
    # Quoting them would only make them text.
    ("number", "yes"): (
        "'x: yes' is read as 'True', but 'x' is a number: write a number, without quotes"
    ),
    ("number", ""): ("'x:' is read as 'None', but 'x' is a number: write a number, without quotes"),
    ("number", "{a: b}"): (
        "'x' is a list or a mapping, but 'x' is a number: write a number, without quotes"
    ),
}


@pytest.mark.parametrize(("value_type", "written"), MISTYPED)
def test_a_value_of_another_type_than_the_declared_one_is_reported(
    tmp_path: Path, value_type: str, written: str
):
    _, problems = _run(tmp_path, f"{DOMAIN}  x: {written}\n---\n{_declared(value_type)}")

    [problem] = problems
    assert problem.endswith(f"kind=DOMAIN line 5: {MISTYPED[value_type, written]}{LEFT_OUT}")


@pytest.mark.parametrize(
    ("value_type", "written"),
    [
        ("string", "some text"),
        ("string", "'1.10'"),
        ("string", "'yes'"),
        ("rich_text", "'# Title'"),
        ("number", "42"),
        ("number", "-1.5"),
        ("number", "[1, 2.5]"),
        ("date", "2026-12-24"),
        ("date", "'2026-12-24'"),
        ("urn", "'urn:li:corpuser:bob'"),
        ("string", "[a, b]"),
        ("string", "[]"),
    ],
)
def test_a_value_of_the_declared_type_is_not_reported(
    tmp_path: Path, value_type: str, written: str
):
    text = f"{DOMAIN}  x: {written}\n---\n{_declared(value_type)}"

    assert _findings(tmp_path, text) == []


@pytest.mark.parametrize("written", ["1.10", "text", "[1, a]"])
def test_the_value_of_an_undeclared_property_has_no_type_to_match(tmp_path: Path, written: str):
    assert _findings(tmp_path, f"{DOMAIN}  x: {written}\n") == []


@pytest.mark.parametrize("order", [1, -1], ids=["after", "before"])
def test_the_declaration_may_be_in_a_file_read_before_or_after(tmp_path: Path, order: int):
    files = [f"{DOMAIN}  x: 1.10\n", _declared("string")][::order]

    assert len(_findings(tmp_path, *files)) == 1


@pytest.mark.parametrize("name", ["x", "'urn:li:structuredProperty:x'"])
def test_the_property_may_be_named_by_its_urn(tmp_path: Path, name: str):
    assert len(_findings(tmp_path, f"{DOMAIN}  {name}: 1.10\n---\n{_declared('string')}")) == 1


def test_each_value_of_a_list_is_checked(tmp_path: Path):
    text = f"{DOMAIN}  x:\n    - a\n    - 1.10\n    - no\n    - [b]\n---\n{_declared('string')}"

    _, [problem] = _run(tmp_path, text)

    assert problem.endswith(
        "kind=DOMAIN "
        "line 7: 'x: 1.10' is read as the number 1.1, but 'x' is a string: quote it; "
        "line 8: 'x: no' is read as 'False': quote it; "
        "line 9: 'x' is a list or a mapping, read as \"['b']\": write it as text"
        f"{LEFT_OUT}"
    )


def test_the_properties_of_a_column_are_checked(tmp_path: Path):
    text = (
        "kind: DATASET\nplatform: p\nname: n\nschema:\n  fields:\n"
        "    - {fieldPath: id, type: string, structuredProperties: {x: 1.10}}\n"
    )

    _, [problem] = _run(tmp_path, f"{text}---\n{_declared('string')}")

    assert "kind=DATASET line 6: 'x: 1.10'" in problem


def test_a_value_reached_through_an_anchor_or_a_merge_is_checked(tmp_path: Path):
    text = (
        "kind: DOMAIN\nid: d\nname: D\nlinks: [{url: &version '1', description: d}]\n"
        "structuredProperties: {<<: {x: 1.10}, y: *version}\n---\n"
    )

    _, [problem] = _run(tmp_path, text + _declared("string") + "---\n" + _declared("number", "y"))

    assert "'x: 1.10'" in problem
    assert "'y: 1' is read as '1', but 'y' is a number" in problem


def test_a_malformed_name_or_a_value_without_text_does_not_stop_the_run(tmp_path: Path):
    chain = "x-chain:\n  - &a0 [1]\n"
    chain += "".join(f"  - &a{i} [*a{i - 1}]\n" for i in range(1, 3000))
    source = _source(
        tmp_path,
        f"{DOMAIN}  '': 1.10\n---\nkind: DOMAIN\nid: e\nname: E\n{chain}"
        "structuredProperties: {x: [*a2999]}\n---\nkind: TAG\nname: ok\n",
    )

    assert "urn:li:tag:ok" in {wu.get_urn() for wu in source.get_workunits_internal()}


def test_a_number_too_long_for_a_text_is_reported(tmp_path: Path):
    text = f"{DOMAIN}  x: 0x{'F' * 6000}\n---\n{_declared('string')}"

    [finding] = _findings(tmp_path, text)

    assert isinstance(finding, InvalidStructuredValues)
    [value] = finding.values
    assert value.emitted == "..."


def test_a_strict_run_fails_before_anything_is_emitted(tmp_path: Path):
    source = _source(tmp_path, f"{DOMAIN}  x: 1.10\n---\n{_declared('string')}", strict=True)
    emitted = []

    with pytest.raises(ConfigurationError, match=r"'x: 1\.10' is read as the number 1\.1"):
        for wu in source.get_workunits():
            emitted.append(wu)

    assert emitted == []


DATE = "2026-12-24T10:00:00Z"
READ_AS = f"'x: {DATE}' is read as '2026-12-24 10:00:00+00:00'"


@pytest.mark.parametrize(
    ("value_type", "advice"),
    [
        ("string", ": quote it"),
        ("rich_text", ": quote it"),
        ("urn", ": quote it"),
        (None, ": quote it"),
    ],
)
def test_a_date_with_a_time_that_yaml_rewrites_is_reported_and_still_emitted(
    tmp_path: Path, value_type: str | None, advice: str
):
    declaration = f"---\n{_declared(value_type)}" if value_type else ""

    values, problems = _run(tmp_path, f"{DOMAIN}  x: {DATE}\n{declaration}")

    assert values == ["2026-12-24 10:00:00+00:00"]
    assert problems == [f"{tmp_path / 'a.yml'}: kind=DOMAIN line 5: {READ_AS}{advice}"]


# Written -> how it is read.
NOT_A_DAY = {
    DATE: "'x: 2026-12-24T10:00:00Z' is read as '2026-12-24 10:00:00+00:00'",
    f"'{DATE}'": "'x: 2026-12-24T10:00:00Z' is read as '2026-12-24T10:00:00Z'",
    "2026-12-24 10:00:00": "'x: 2026-12-24 10:00:00' is read as '2026-12-24 10:00:00'",
    "next week": "'x: next week' is read as 'next week'",
    "24/12/2026": "'x: 24/12/2026' is read as '24/12/2026'",
    "2026-1-31": "'x: 2026-1-31' is read as '2026-1-31'",
    "'2026-02-30'": "'x: 2026-02-30' is read as '2026-02-30'",
    "'20261224'": "'x: 20261224' is read as '20261224'",
    "2026-W52-4": "'x: 2026-W52-4' is read as '2026-W52-4'",
    "'0999-12-31'": "'x: 0999-12-31' is read as '0999-12-31'",
    "''": "'x:' is read as ''",
    "yes": "'x: yes' is read as 'True'",
    "": "'x:' is read as 'None'",
    "{a: b}": "'x' is a list or a mapping",
}


@pytest.mark.parametrize("written", NOT_A_DAY)
def test_a_value_of_a_date_property_that_is_not_a_day_is_reported_and_left_out(
    tmp_path: Path, written: str
):
    values, [problem] = _run(tmp_path, f"{DOMAIN}  x: {written}\n---\n{_declared('date')}")

    assert values == []
    assert problem.endswith(
        f"line 5: {NOT_A_DAY[written]}, but 'x' is a date: write it as YYYY-MM-DD{LEFT_OUT}"
    )


@pytest.mark.parametrize("day", ["1000-01-01", "2024-02-29", "9999-12-31"])
@pytest.mark.parametrize("quote", ["", "'"])
def test_a_day_is_emitted_for_a_date_property(tmp_path: Path, day: str, quote: str):
    text = f"{DOMAIN}  x: {quote}{day}{quote}\n---\n{_declared('date')}"

    assert _run(tmp_path, text) == ([day], [])


def test_a_date_with_a_time_has_the_wrong_type_for_a_number(tmp_path: Path):
    values, [problem] = _run(tmp_path, f"{DOMAIN}  x: {DATE}\n---\n{_declared('number')}")

    assert values == []
    assert problem.endswith(
        f"line 5: {READ_AS}, but 'x' is a number: write a number, without quotes{LEFT_OUT}"
    )


@pytest.mark.parametrize("value_type", ["string", "rich_text", "urn", None])
@pytest.mark.parametrize("written", ["2026-12-24", "2026-12-24 10:00:00", f'"{DATE}"'])
def test_a_date_whose_text_does_not_change_is_not_reported(
    tmp_path: Path, written: str, value_type: str | None
):
    declaration = f"---\n{_declared(value_type)}" if value_type else ""

    assert _findings(tmp_path, f"{DOMAIN}  x: {written}\n{declaration}") == []


def test_only_the_rewritten_items_of_a_list_are_reported(tmp_path: Path):
    text = f"{DOMAIN}  x:\n    - 2026-12-24\n    - {DATE}\n    - '{DATE}'\n---\n"

    values, [problem] = _run(tmp_path, text + _declared("string"))

    assert values == ["2026-12-24", "2026-12-24 10:00:00+00:00", DATE]
    assert problem.endswith(f"kind=DOMAIN line 7: {READ_AS}: quote it")


def test_a_rewritten_date_that_is_not_allowed_gives_one_report(tmp_path: Path):
    definition = f"{_declared('string')}allowedValues: [{{value: '{DATE}'}}]\n"

    values, [problem] = _run(tmp_path, f"{DOMAIN}  x: {DATE}\n---\n{definition}")

    assert values == []
    assert problem.count("line 5") == 1
    assert "read as 2026-12-24 10:00:00+00:00, isn't one of the allowed values" in problem


def test_a_strict_run_fails_on_a_rewritten_date_before_anything_is_emitted(tmp_path: Path):
    source = _source(tmp_path, f"{DOMAIN}  x: {DATE}\n---\n{_declared('string')}", strict=True)
    emitted = []

    with pytest.raises(ConfigurationError, match="is read as '2026-12-24 10:00:00"):
        for wu in source.get_workunits():
            emitted.append(wu)

    assert emitted == []
