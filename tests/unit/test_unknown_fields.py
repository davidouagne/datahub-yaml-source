"""A field that the models don't describe is reported at any depth, with its path (#291).
Seam: `load_repository`."""

import re
from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import (
    FileScanned,
    LoadingFinding,
    ParseFailure,
    UnknownFields,
)
from datahub_yaml_source.path_entries import LocalPathEntry
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

ROOT = Path(__file__).parents[2]
DATASET = "kind: DATASET\nname: db.t\nplatform: postgres\n"
PROFILE = "aspectName: DATASET_PROFILE\ndataset: {platform: p, name: n}\ntimestampMillis: 1\n"
OPERATION = (
    "aspectName: OPERATION\ndataset: {platform: p, name: n}\ntimestampMillis: 1\n"
    "operationType: INSERT\nlastUpdatedTimestamp: 1\n"
)
ASSERTION_RUN = (
    "aspectName: ASSERTION_RUN_EVENT\nassertionUrn: urn:li:assertion:a\ntimestampMillis: 1\n"
    "runId: r\nasserteeUrn: u\n"
)
RAW_ASPECTS = {
    "DATASET_PROFILE": PROFILE,
    "OPERATION": OPERATION,
    "DATASET_USAGE_STATISTICS": PROFILE.replace("DATASET_PROFILE", "DATASET_USAGE_STATISTICS"),
    "ASSERTION_RUN_EVENT": ASSERTION_RUN,
    "DATA_PROCESS_INSTANCE_RUN_EVENT": "aspectName: DATA_PROCESS_INSTANCE_RUN_EVENT\n"
    "dataProcessInstanceUrn: urn:li:dataProcessInstance:i\ntimestampMillis: 1\n"
    "status: COMPLETE\n",
}


def _findings(tmp_path: Path, text: str) -> list[LoadingFinding]:
    (tmp_path / "a.yml").write_text(text)
    findings: list[LoadingFinding] = []
    load_repository([LocalPathEntry(str(tmp_path))], findings.append)
    return [f for f in findings if not isinstance(f, FileScanned)]


def _unknown(tmp_path: Path, text: str) -> list[str]:
    findings = _findings(tmp_path, text)
    assert all(isinstance(f, UnknownFields) for f in findings), findings
    return [path for f in findings for path in f.paths]


@pytest.mark.parametrize(
    ("text", "paths"),
    [
        pytest.param(
            DATASET + "schema: {fields: [{fieldPath: id, type: string, descripton: x}]}\n",
            ["schema.fields[0].descripton"],
            id="in a list, under an alias",
        ),
        pytest.param(
            DATASET + "owners: {owner: bob, typ: X}\n",
            ["owners.typ"],
            id="in one item given for a list",
        ),
        pytest.param(
            DATASET + "container: {platform: postgres, database: db, shema: public}\n",
            ["container.shema"],
            id="in a mapping",
        ),
        pytest.param(
            DATASET + "schema_block: {fields: []}\nschema: {fields: []}\n",
            ["schema_block"],
            id="a second spelling of a field, not read",
        ),
        pytest.param(
            DATASET + "schema: {fields: [], 1: x}\n", ["schema.1"], id="a key that isn't text"
        ),
        pytest.param(
            "kind: ASSERTION\nid: a\nproperties: {name: n, nam: x}\n"
            "assertion: {type: SQL, entityUrn: u, value: {max: 1}}\n",
            ["assertion.value.max", "properties.nam"],
            id="in properties that have a model, and in a value of any type",
        ),
        pytest.param(
            PROFILE.replace("name: n", "name: n, envv: DEV"),
            ["dataset.envv"],
            id="in the dataset of a raw aspect",
        ),
        pytest.param(PROFILE + "rowCuont: 5\n", ["rowCuont"], id="in the payload of a raw aspect"),
        pytest.param(
            PROFILE + "eventGranularity: {unit: DAY, multipel: 1}\n"
            "fieldProfiles: [{fieldPath: id, distinctValueFrequencies: "
            "[{value: 1, frequency: 2, freq: 3}]}]\n",
            ["eventGranularity.multipel", "fieldProfiles[0].distinctValueFrequencies[0].freq"],
            id="in the nested objects of a payload",
        ),
        pytest.param(
            OPERATION + "affectedDatasets: [{platform: p, name: n, envv: DEV}]\n",
            ["affectedDatasets[0].envv"],
            id="in the affected datasets of a raw aspect",
        ),
        pytest.param(
            PROFILE + "assertionUrn: urn:li:assertion:a\n",
            ["assertionUrn"],
            id="a reference that the aspectName doesn't use",
        ),
        *(
            pytest.param(text + "entityUrn: urn:li:tag:a\n", ["entityUrn"], id=f"entityUrn {name}")
            for name, text in RAW_ASPECTS.items()
        ),
    ],
)
def test_an_unknown_field_is_reported_with_its_path(tmp_path: Path, text: str, paths: list[str]):
    assert _unknown(tmp_path, text) == paths


@pytest.mark.parametrize(
    "text",
    [
        DATASET + "properties: {anything: 1, nested: {any: 1}}\n",
        DATASET + "structuredProperties: {org.any: [1, 2]}\n",
        DATASET + "schema: {fields: [{fieldPath: id, type: string, "
        "structuredProperties: {org.any: x}}]}\n",
        "kind: MLMODEL\nname: m\nplatform: mlflow\nhyperParameters: {any: 1}\n",
        "kind: SERVICE\nid: s\ndisplayName: S\nmcpServer: {url: u, customHeaders: {X-Any: x}}\n",
        OPERATION + "customProperties: {any: x}\n",
        ASSERTION_RUN + "result: {type: SUCCESS, nativeResults: {any: x}}\n",
    ],
)
def test_a_free_form_zone_has_no_unknown_field(tmp_path: Path, text: str):
    # A mapping as a property value is reported, but not as an unknown field.
    assert [f for f in _findings(tmp_path, text) if isinstance(f, UnknownFields)] == []


REQUIRED_PAYLOAD_FIELDS = [
    *(("OPERATION", field) for field in ("dataset", "operationType", "lastUpdatedTimestamp")),
    *(("ASSERTION_RUN_EVENT", field) for field in ("assertionUrn", "runId", "asserteeUrn")),
    ("DATA_PROCESS_INSTANCE_RUN_EVENT", "dataProcessInstanceUrn"),
    ("DATA_PROCESS_INSTANCE_RUN_EVENT", "status"),
    ("DATASET_PROFILE", "dataset"),
    ("DATASET_USAGE_STATISTICS", "dataset"),
    *((name, "timestampMillis") for name in RAW_ASPECTS),
]


@pytest.mark.parametrize(("aspect_name", "field"), REQUIRED_PAYLOAD_FIELDS)
def test_a_missing_field_of_a_raw_aspect_is_named(tmp_path: Path, aspect_name: str, field: str):
    text = re.sub(rf"^{field}: .*\n", "", RAW_ASPECTS[aspect_name], flags=re.M)

    [failure] = _findings(tmp_path, text)

    assert isinstance(failure, ParseFailure)
    assert re.search(rf"^{field}\n +Field required", failure.cause, re.M)


@pytest.mark.parametrize("name", ["PROFILE", "[PROFILE]"])
def test_an_unsupported_aspect_name_lists_the_supported_ones(tmp_path: Path, name: str):
    [failure] = _findings(tmp_path, f"aspectName: {name}\nentityUrn: urn:li:tag:a\n")

    assert isinstance(failure, ParseFailure)
    written = "['PROFILE']" if name.startswith("[") else name
    assert failure.cause == (
        f"Invalid document: Unsupported raw aspectName '{written}'. Supported: "
        "['ASSERTION_RUN_EVENT', 'DATASET_PROFILE', 'DATASET_USAGE_STATISTICS', "
        "'DATA_PROCESS_INSTANCE_RUN_EVENT', 'OPERATION']"
    )


def test_a_normal_run_ignores_the_field_and_a_strict_run_emits_nothing(tmp_path: Path):
    (tmp_path / "a.yml").write_text(
        DATASET + "schema: {fields: [{fieldPath: id, type: string, descripton: x}]}\n"
    )

    def source(strict: bool) -> YamlSource:
        config = YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        )
        return YamlSource(config, PipelineContext(run_id="t"))

    normal = source(strict=False)
    assert "schemaMetadata" in [wu.metadata.aspectName for wu in normal.get_workunits()]
    [problem] = normal.report.document_problems
    assert "kind=DATASET unexpected field(s): ['schema.fields[0].descripton']" in problem

    emitted = []
    with pytest.raises(ConfigurationError, match="descripton"):
        for wu in source(strict=True).get_workunits():
            emitted.append(wu)
    assert emitted == []


def _documentation_examples() -> list[str]:
    """The YAML examples that hold metadata documents, not recipes. The one showing a
    duplicate key is wrong on purpose."""
    pages = [*(ROOT / "docs" / "sources" / "yaml").glob("*.md"), ROOT / "README.md"]
    blocks = [
        block
        for page in pages
        for block in re.findall(r"^```yaml\n(.*?)^```", page.read_text("utf-8"), re.M | re.S)
    ]
    return [
        block
        for block in blocks
        if re.search(r"^(kind|aspectName):", block, re.M) and "# missing `---` here" not in block
    ]


def test_every_documentation_example_loads_without_a_problem(tmp_path: Path):
    examples = _documentation_examples()
    assert examples
    for example in examples:
        assert _findings(tmp_path, example) == [], example


def test_every_integration_fixture_loads_without_a_problem():
    findings: list[LoadingFinding] = []
    resources = ROOT / "tests" / "integration" / "yaml_source" / "resources"
    load_repository([LocalPathEntry(str(resources))], findings.append)
    assert findings
    assert all(isinstance(f, FileScanned) for f in findings), findings
