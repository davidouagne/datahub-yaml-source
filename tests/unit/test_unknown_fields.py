"""A field that the models don't describe is reported at any depth, with its path (#291).
Seam: `load_repository`."""

import re
from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import FileScanned, LoadingFinding, UnknownFields
from datahub_yaml_source.path_entries import LocalPathEntry
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

ROOT = Path(__file__).parents[2]
DATASET = "kind: DATASET\nname: db.t\nplatform: postgres\n"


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
            "aspectName: DATASET_PROFILE\ndataset: {platform: p, name: n, envv: DEV}\n"
            "rowCount: 5\n",
            ["dataset.envv"],
            id="in the dataset of a raw aspect",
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
    ],
)
def test_a_free_form_zone_has_no_unknown_field(tmp_path: Path, text: str):
    assert _findings(tmp_path, text) == []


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
