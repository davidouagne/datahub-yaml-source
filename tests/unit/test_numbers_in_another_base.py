"""A number that YAML reads in base 8, 16, 2 or 60 is a Document problem in any field (#361,
REQ-407).

Seams: `load_repository` for what is found, `YamlSource` for what a run does about it."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import (
    AmbiguousValues,
    FileScanned,
    LoadingFinding,
    NumberInAnotherBase,
    ParseFailure,
    UnknownFields,
)
from datahub_yaml_source.path_entries import LocalPathEntry
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

TAG = "kind: TAG\nname: t\n"
DOMAIN = "kind: DOMAIN\nid: d\nname: D\n"
PROPERTY = "kind: STRUCTURED_PROPERTY\nqualifiedName: x\nvalueType: {}\n"
PROFILE = (
    "aspectName: DATASET_PROFILE\ndataset: {platform: p, name: n}\ntimestampMillis: 1\n"
    "columnCount: 1\n"
)
SQL = (
    "kind: ASSERTION\nid: a\nassertion:\n  type: SQL\n"
    "  entityUrn: urn:li:dataset:(urn:li:dataPlatform:p,n,PROD)\n  statement: SELECT 1\n"
)
ADVICE = "quote it, or write the number in base 10"


def _findings(tmp_path: Path, text: str) -> list[LoadingFinding]:
    (tmp_path / "a.yml").write_text(text)
    findings: list[LoadingFinding] = []
    load_repository([LocalPathEntry(str(tmp_path))], findings.append)
    return [f for f in findings if not isinstance(f, FileScanned)]


def _numbers(tmp_path: Path, text: str) -> list[tuple[int, str, str, str]]:
    """Line, path, text written and number read of each one reported."""
    return [
        (value.line, value.path, value.written, value.read)
        for finding in _findings(tmp_path, text)
        if isinstance(finding, AmbiguousValues)
        for value in finding.values
        if isinstance(value, NumberInAnotherBase)
    ]


def _source(tmp_path: Path, text: str, *, strict: bool = False) -> YamlSource:
    (tmp_path / "a.yml").write_text(text)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _run(tmp_path: Path, text: str) -> tuple[str, list[str]]:
    """What a normal run emits, as text, and its problems but the undeclared references."""
    source = _source(tmp_path, text)
    aspects = [wu.metadata.to_obj()["aspect"]["value"] for wu in source.get_workunits()]
    emitted = "\n".join(aspects)
    problems = [p for p in source.report.document_problems if "undeclared" not in p]
    return emitted, [p.removeprefix(f"{tmp_path / 'a.yml'}: ") for p in problems]


@pytest.mark.parametrize("sign", ["", "-", "+"])
@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("010", "8"),
        ("0123", "83"),
        ("07", "7"),
        ("00", "0"),
        ("0_17", "15"),
        ("0x1F", "31"),
        ("0b101", "5"),
        ("12:30", "750"),
        ("190:20:30", "685230"),
        ("1:30.5", "90.5"),
    ],
)
def test_a_number_in_another_base_is_reported(tmp_path: Path, sign: str, written: str, read: str):
    minus = "-" if sign == "-" and read != "0" else ""

    found = _numbers(tmp_path, f"{TAG}x: {sign}{written}\n")

    assert found == [(3, "x", f"{sign}{written}", f"{minus}{read}")]


@pytest.mark.parametrize(
    "written",
    [
        *("0", "-0", "+5", "42", "1.10", "0.10", "-0.5", "1_000", ".5", "1.0e+3", ".inf", ".nan"),
        *("'010'", '"12:30"', "!!str 010", "!!int 010", "!!float 1:30", "|-\n  010"),
        *("08", "0189", "08:30", "1e3", "12:60", "0o17", "2026-12-24", "yes", "~", "text"),
    ],
)
def test_any_other_scalar_is_not_reported(tmp_path: Path, written: str):
    assert _numbers(tmp_path, f"{TAG}x: {written}\n") == []


# Document, what is emitted, and the problem: the table of the issue.
FIELDS = {
    "value of an assertion": (
        f"{SQL}  value: 12:30\n",
        '"value": "750"',
        f"kind=ASSERTION line 7: 'assertion.value: 12:30' is read as the number 750: {ADVICE}",
    ),
    "value of an assertion, with IN": (
        f"{SQL.replace('SQL', 'FIELD').replace('  statement: SELECT 1', '  fieldType: FIELD_VALUES')}"
        "  fieldPath: id\n  dataType: string\n  operator: IN\n  value: [08:30, 12:30]\n",
        r"[\"08:30\", 750]",
        "kind=ASSERTION line 10: 'assertion.value[1]: 12:30' is read as the number 750: " + ADVICE,
    ),
    "allowed values": (
        PROPERTY.format("number") + "allowedValues:\n  - value: 010\n  - value: 12:30\n",
        '[{"value": {"double": 8}}, {"value": {"double": 750}}]',
        f"kind=STRUCTURED_PROPERTY line 5: 'allowedValues[0].value: 010' is read as the number 8: "
        f"{ADVICE}; line 6: 'allowedValues[1].value: 12:30' is read as the number 750: {ADVICE}",
    ),
    "value frequencies": (
        f"{PROFILE}fieldProfiles:\n"
        "  - {fieldPath: id, distinctValueFrequencies: [{value: 010, frequency: 1}]}\n",
        '"value": "8"',
        "aspectName=DATASET_PROFILE line 6: 'fieldProfiles[0].distinctValueFrequencies[0].value: "
        "010' is emitted as '8': quote it",
    ),
    "row count": (
        f"{PROFILE}rowCount: 0123\n",
        '"rowCount": 83',
        f"aspectName=DATASET_PROFILE line 5: 'rowCount: 0123' is read as the number 83: {ADVICE}",
    ),
    "structured property": (
        f"{DOMAIN}structuredProperties: {{x: 0123}}\n---\n{PROPERTY.format('number')}",
        '{"double": 83}',
        "kind=DOMAIN line 4: 'structuredProperties.x: 0123' is read as the number 83: " + ADVICE,
    ),
}


@pytest.mark.parametrize("field", FIELDS)
def test_it_is_reported_in_any_field_and_emitted_as_before(tmp_path: Path, field: str):
    document, expected, problem = FIELDS[field]

    emitted, problems = _run(tmp_path, document)

    assert problems == [problem]
    assert expected in emitted


def test_only_the_items_read_as_numbers_are_reported(tmp_path: Path):
    assert _numbers(tmp_path, f"{TAG}x: [08, 07, 08]\n") == [(3, "x[1]", "07", "7")]


@pytest.mark.parametrize("zone", ["properties", "x-unknown, properties"])
def test_a_number_in_a_property_map_keeps_its_own_report(tmp_path: Path, zone: str):
    shared = "x-unknown: &p {v: 010}\n" if "," in zone else ""
    value = "*p" if shared else "{v: 010}"
    text = f"kind: DATASET\nplatform: p\nname: n\n{shared}properties: {value}\n"

    _, problems = _run(tmp_path, text)

    assert [p for p in problems if "unexpected" not in p] == [
        "kind=DATASET line 4: 'v: 010' is emitted as '8': quote it"
    ]


def test_a_list_in_a_property_map_is_reported_as_a_list_only(tmp_path: Path):
    text = "kind: DATASET\nplatform: p\nname: n\nproperties: {v: [010]}\n"

    assert _numbers(tmp_path, text) == []
    assert len(_findings(tmp_path, text)) == 1


@pytest.mark.parametrize("value_type", ["string", "number", None])
@pytest.mark.parametrize("value", ["0123", "[0123]"])
def test_a_structured_property_gives_one_report(tmp_path: Path, value_type: str | None, value: str):
    declaration = f"---\n{PROPERTY.format(value_type)}" if value_type else ""

    _, problems = _run(tmp_path, f"{DOMAIN}structuredProperties: {{x: {value}}}\n{declaration}")

    [problem] = problems
    assert ("but 'x' is a string" in problem) == (value_type == "string")
    assert ("'structuredProperties.x" in problem) == (value_type != "string")


def test_a_value_shared_with_a_mistyped_structured_property_is_reported_once(tmp_path: Path):
    text = f"{DOMAIN}x: &v 010\nstructuredProperties: {{x: *v}}\n---\n{PROPERTY.format('string')}"

    assert _numbers(tmp_path, text) == []
    assert len([f for f in _findings(tmp_path, text) if not isinstance(f, UnknownFields)]) == 1


@pytest.mark.parametrize(
    ("fields", "path"),
    [
        ("x: &v [010]\nproperties: {a: *v}\n", "x[0]"),
        ("properties: {a: &v [010]}\nx: *v\n", "x[0]"),
        ("x: &v {b: [010]}\nproperties: *v\n", "x.b[0]"),
        ("properties: &v {b: [010]}\nx: *v\n", "x.b[0]"),
        ("structuredProperties: {a: &v {b: 010}}\nx: *v\n", "x.b"),
        ("structuredProperties: {a: [&v {b: 010}]}\nx: *v\n", "x.b"),
        ("structuredProperties: {a: &v [[010]]}\nx: *v\n", "x[0][0]"),
    ],
)
def test_a_number_in_a_list_or_a_mapping_shared_with_a_property_is_not_missed(
    tmp_path: Path, fields: str, path: str
):
    # The property only says that its value is a list or a mapping.
    found = _numbers(tmp_path, f"kind: DATASET\nplatform: p\nname: n\n{fields}")

    assert [(where, written) for _, where, written, _ in found] == [(path, "010")]


@pytest.mark.parametrize(
    "text",
    [
        "x: &v 010\ny: *v\n",
        "x: &v\n  010\ny: [*v, *v]\n",
        "x: &m {v: 010}\ny: *m\n",
        "x: &m {v: 010}\ny: {<<: *m}\n",
        "x: &m {v: 010}\n<<: *m\n",
        "x: {y: &m {v: 010}}\nz: {<<: [{w: 1}, *m], v: 1}\n",
    ],
)
def test_a_value_shared_by_an_anchor_is_reported_once_where_it_is_written(
    tmp_path: Path, text: str
):
    [(line, path, written, read)] = _numbers(tmp_path, TAG + text)

    assert (written, read) == ("010", "8")
    assert line == (4 if "&v\n" in text else 3)
    assert path in ("x", "x.v", "x.y.v")


def test_a_number_in_a_frequency_shared_with_another_field_is_not_missed(tmp_path: Path):
    frequencies = "distinctValueFrequencies: [&v {value: [010], frequency: 011}]"
    text = f"{PROFILE}fieldProfiles:\n  - {{fieldPath: id, {frequencies}}}\nx: *v\n"

    found = [(path, written) for _, path, written, _ in _numbers(tmp_path, text)]

    assert found == [
        ("fieldProfiles[0].distinctValueFrequencies[0].frequency", "011"),
        ("x.value[0]", "010"),
    ]


def test_a_property_map_that_holds_itself_is_checked(tmp_path: Path):
    text = "kind: DATASET\nplatform: p\nname: n\nproperties: &p {a: *p, b: [010]}\nx: *p\n"

    assert [path for _, path, _, _ in _numbers(tmp_path, text)] == ["x.b[0]"]


@pytest.mark.parametrize(
    ("value", "reported"),
    [("1", ["011", "012"]), ("013", ["011", "012", "013"]), ("*v", ["010", "011", "012"])],
)
def test_keys_that_look_like_a_path_do_not_confuse_the_check(
    tmp_path: Path, value: str, reported: list[str]
):
    # An empty key that leads back to the top, and the path of a property as a key.
    text = (
        "&r\nkind: DATASET\nplatform: p\nname: n\nproperties: {a: &v [010]}\n"
        f"z: 011\n'properties.a': {value}\n'': *r\n'properties.b': 012\n"
    )

    assert sorted(written for _, _, written, _ in _numbers(tmp_path, text)) == reported


def test_a_value_brought_by_a_merge_is_reported_unless_it_is_overridden(tmp_path: Path):
    text = f"{TAG}x:\n  <<: {{a: 010, b: 011}}\n  b: 1\n"

    assert _numbers(tmp_path, text) == [(4, "x.a", "010", "8")]


def test_a_document_that_holds_itself_is_checked(tmp_path: Path):
    text = f"{TAG}x: &x\n  self: *x\n  items: &i [010, *i]\n"

    assert _numbers(tmp_path, text) == [(5, "x.items[0]", "010", "8")]


def test_a_number_nested_very_deep_or_too_long_to_show_does_not_stop_the_run(tmp_path: Path):
    chain = "x-chain:\n  - &a0 [010]\n"
    chain += "".join(f"  - &a{i} [*a{i - 1}]\n" for i in range(1, 3000))
    text = f"{TAG}{chain}x-long: 0x{'F' * 6000}\n---\nkind: TAG\nname: ok\n"
    source = _source(tmp_path, text)

    emitted = {wu.get_urn() for wu in source.get_workunits()}

    assert "urn:li:tag:ok" in emitted
    [problem] = list(source.report.ambiguous_values)
    assert "'x-chain[0][0]: 010' is read as the number 8" in problem
    assert "FFF...' is read as the number ...: " in problem
    assert len(problem) < 700


def test_the_key_of_a_mapping_is_not_a_value(tmp_path: Path):
    assert _numbers(tmp_path, f"{TAG}x: {{010: a}}\n") == []


def test_each_document_reports_its_own_numbers(tmp_path: Path):
    text = f"{TAG}x: 010\n---\nkind: TAG\nname: u\n---\n{DOMAIN}y: {{z: 011}}\n"

    findings = [f for f in _findings(tmp_path, text) if isinstance(f, AmbiguousValues)]

    assert [(f.document, len(f.values)) for f in findings] == [("kind=TAG", 1), ("kind=DOMAIN", 1)]


def test_a_refused_document_gets_nothing_more(tmp_path: Path):
    [finding] = _findings(tmp_path, "kind: TAG\nname: 010\nx: 011\n")

    assert isinstance(finding, ParseFailure)


def test_a_strict_run_fails_before_anything_is_emitted(tmp_path: Path):
    source = _source(tmp_path, f"{TAG}---\n{PROFILE}rowCount: 0123\n", strict=True)
    emitted = []

    with pytest.raises(ConfigurationError, match="'rowCount: 0123' is read as the number 83"):
        for wu in source.get_workunits():
            emitted.append(wu)

    assert emitted == []
