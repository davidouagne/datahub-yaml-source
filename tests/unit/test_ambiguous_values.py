"""A value of a property map that YAML rewrites is a Document problem (#296, REQ-401 to 403, 406).

Seams: `load_repository` for what is found, `YamlSource` for what a run does about it."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.metadata.schema_classes import DatasetPropertiesClass

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import AmbiguousValues, FileScanned, LoadingFinding
from datahub_yaml_source.path_entries import LocalPathEntry
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

DATASET = "kind: DATASET\nplatform: postgres\nname: db.t\n"
# Written value -> what is emitted.
REWRITTEN = {
    "1.10": "1.1",
    "0123": "83",
    "NO": "False",
    "yes": "True",
    "on": "True",
    "12:30": "750",
    "": "None",
    "~": "None",
    "null": "None",
    "1_000": "1000",
    "0x1F": "31",
    "+1": "1",
    ".5": "0.5",
    "0.00001": "1e-05",
    "2026-12-24T10:00:00Z": "2026-12-24 10:00:00+00:00",
}
UNCHANGED = [
    "42",
    "-7",
    "1.5",
    "2026-12-24",
    "2026-12-24 10:00:00",
    "true",
    "True",
    "FALSE",
    "false",
    "some text",
    "1.10.2",
    "'1.10'",
    '"1.10"',
    "'NO'",
    "''",
    "!!str 1.10",
    "|-\n    1.10",
]


def _findings(tmp_path: Path, text: str) -> list[LoadingFinding]:
    (tmp_path / "a.yml").write_text(text)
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


def _problem(tmp_path: Path, text: str) -> str:
    """The only Document problem of a normal run over `text`."""
    source = _source(tmp_path, text)
    list(source.get_workunits_internal())
    [problem] = source.report.document_problems
    return problem


@pytest.mark.parametrize("written", REWRITTEN)
def test_a_rewritten_value_is_reported_and_emitted_as_before(tmp_path: Path, written: str):
    source = _source(tmp_path, f"{DATASET}properties:\n  version: {written}\n")

    aspects = [wu.get_aspect_of_type(DatasetPropertiesClass) for wu in source.get_workunits()]

    [properties] = [aspect for aspect in aspects if aspect]
    emitted = REWRITTEN[written]
    assert properties.customProperties == {"version": emitted}
    [problem] = source.report.document_problems
    text = f"version: {written}".rstrip()
    assert problem == (
        f"{tmp_path / 'a.yml'}: kind=DATASET line 5: '{text}' is emitted as '{emitted}': quote it"
    )


@pytest.mark.parametrize("written", UNCHANGED)
def test_a_value_emitted_as_written_is_not_reported(tmp_path: Path, written: str):
    assert _findings(tmp_path, f"{DATASET}properties:\n  version: {written}\n") == []


@pytest.mark.parametrize(("written", "emitted"), [("[1, 2]", "[1, 2]"), ("{b: x}", "{'b': 'x'}")])
def test_a_list_or_a_mapping_is_reported(tmp_path: Path, written: str, emitted: str):
    problem = _problem(tmp_path, f"{DATASET}properties:\n  a: {written}\n")

    assert f"line 5: 'a' is a list or a mapping, emitted as \"{emitted}\"" in problem


@pytest.mark.parametrize(
    "document",
    [
        "kind: MLMODEL\nname: m\nplatform: mlflow\nhyperParameters: {version: 1.10}\n",
        "aspectName: OPERATION\ndataset: {platform: p, name: n}\ntimestampMillis: 1\n"
        "operationType: INSERT\nlastUpdatedTimestamp: 1\ncustomProperties: {version: 1.10}\n",
        "aspectName: ASSERTION_RUN_EVENT\nassertionUrn: urn:li:assertion:a\ntimestampMillis: 1\n"
        "runId: r\nasserteeUrn: urn:li:assertion:a\n"
        "result: {type: SUCCESS, nativeResults: {version: 1.10}}\n",
    ],
    ids=["hyperParameters", "customProperties", "nativeResults"],
)
def test_the_other_property_maps_are_checked(tmp_path: Path, document: str):
    assert "'version: 1.10' is emitted as '1.1': quote it" in _problem(tmp_path, document)


def test_the_values_of_other_fields_are_not_checked(tmp_path: Path):
    document = (
        "kind: ASSERTION\nid: a\nproperties: {name: n}\n"
        "assertion: {type: SQL, entityUrn: u, value: 1.10}\n---\n"
        f"{DATASET}structuredProperties: {{org.version: 1.10}}\n"
        "schema: {fields: [{fieldPath: id, type: string, nullable: yes}]}\n"
    )

    assert _findings(tmp_path, document) == []


@pytest.mark.parametrize(
    "properties",
    [
        "properties: *base\n",
        "properties: {<<: *base, other: x}\n",
        "properties: {<<: [{other: x}, *base]}\n",
        "properties: {version: *version}\n",
        "<<: {properties: *base}\n",
    ],
    ids=["alias", "merge", "list of merges", "alias of the value", "merge above"],
)
def test_a_value_reached_through_an_anchor_or_a_merge_is_reported(tmp_path: Path, properties: str):
    # An unknown field may hold anchors: it is the only other thing reported.
    anchors = "x-base: &base {version: &version 1.10}\n"

    findings = _findings(tmp_path, f"{DATASET}{anchors}{properties}")

    [ambiguous] = [f for f in findings if isinstance(f, AmbiguousValues)]
    [value] = ambiguous.values
    assert (value.line, value.key, value.written, value.emitted) == (4, "version", "1.10", "1.1")


def test_a_key_written_in_base64_is_checked_under_its_name(tmp_path: Path):
    assert "'hi: 1.10' is emitted as '1.1'" in _problem(
        tmp_path, f"{DATASET}properties: {{!!binary aGk=: 1.10}}\n"
    )


def test_only_the_value_that_wins_is_checked(tmp_path: Path):
    text = f"{DATASET}properties:\n  <<: {{version: 1.10}}\n  version: '1.10'\n"

    assert _findings(tmp_path, text) == []


def test_a_document_reports_its_values_together_and_shortens_them(tmp_path: Path):
    text = f"{DATASET}properties:\n  a: NO\n  b: x\n  c: 0{'1' * 3000}\n---\n{DATASET}"

    problem = _problem(tmp_path, text.replace("---\n" + DATASET, "---\nkind: TAG\nname: t\n"))

    assert "line 5: 'a: NO' is emitted as 'False': quote it; line 7: 'c: 01" in problem
    assert len(problem.removeprefix(str(tmp_path))) < 500


def test_a_strict_run_fails_before_anything_is_emitted(tmp_path: Path):
    source = _source(tmp_path, f"{DATASET}properties: {{version: 1.10}}\n", strict=True)
    emitted = []

    with pytest.raises(ConfigurationError, match=r"'version: 1\.10' is emitted as '1\.1'"):
        for wu in source.get_workunits():
            emitted.append(wu)

    assert emitted == []


@pytest.mark.parametrize(
    "zone",
    [
        f"properties: {{v: 0x{'F' * 6000}}}\n",
        "x-chain:\n  - &a0 [1]\n"
        + "".join(f"  - &a{i} [*a{i - 1}]\n" for i in range(1, 3000))
        + "properties: {v: *a2999}\n",
    ],
    ids=["a number too long", "lists nested too deep"],
)
def test_a_value_that_may_have_no_text_does_not_stop_the_run(tmp_path: Path, zone: str):
    source = _source(tmp_path, f"{DATASET}{zone}---\nkind: TAG\nname: ok\n")

    # How deep Python can go depends on its version and the platform: where the lists do have
    # a text, the document is emitted and its value reported.
    assert "urn:li:tag:ok" in {wu.get_urn() for wu in source.get_workunits_internal()}
    assert len(source.report.failed_builds) + len(source.report.ambiguous_values) == 1
