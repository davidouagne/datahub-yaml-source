"""An aspect that can't be sent fails its document (#299, REQ-501): it doesn't match the
client's Avro schema, or has a number that JSON can't write (#350).
Seam: `YamlSource.get_workunits`, and `check_emitted_aspects` for patches, which no kind
emits today."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import MetadataChangeProposalClass
from datahub.specific.dataset import DatasetPatchBuilder

from datahub_yaml_source.emitted_aspects import check_emitted_aspects
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

TOO_LONG = 2**63  # One more than an Avro long holds.
DATASET = "dataset: {platform: postgres, name: t}\n"
PROFILE = f"aspectName: DATASET_PROFILE\n{DATASET}timestampMillis: 1\n"


def _source(tmp_path: Path, *documents: str, strict: bool = False) -> YamlSource:
    (tmp_path / "documents.yml").write_text("---\n".join(documents), encoding="utf-8")
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (
            f"{PROFILE}rowCount: {TOO_LONG}\n",
            f"invalid aspect 'datasetProfile': rowCount is {TOO_LONG}, expected null or long",
        ),
        (
            f"{PROFILE}fieldProfiles:\n- {{fieldPath: a}}\n"
            f"- {{fieldPath: b, uniqueCount: {TOO_LONG}, nullCount: {TOO_LONG}}}\n",
            "invalid aspect 'datasetProfile': "
            f"fieldProfiles[1].uniqueCount is {TOO_LONG}, expected null or long; "
            f"fieldProfiles[1].nullCount is {TOO_LONG}, expected null or long",
        ),
        (
            "kind: TAG\nname: first\n---\n"
            "kind: DOMAIN\nid: d\nname: D\n"
            f"deprecation: {{deprecated: true, decommissionTime: {TOO_LONG}}}\n",
            f"invalid aspect 'deprecation': decommissionTime is {TOO_LONG}, expected null or long",
        ),
        (
            f"{PROFILE}rowCount: {hex(16**5000)}\n",
            "invalid aspect 'datasetProfile': "
            "rowCount is an int too long to show, expected null or long",
        ),
    ],
    ids=["field", "nested fields", "not the first aspect", "huge value"],
)
def test_an_invalid_aspect_fails_its_document_only(tmp_path: Path, document: str, message: str):
    source = _source(tmp_path, document, "kind: TAG\nname: last\n")

    emitted = {wu.get_urn() for wu in source.get_workunits()}

    assert "urn:li:tag:last" in emitted
    assert all(urn.startswith("urn:li:tag:") for urn in emitted)
    (failure,) = source.report.failed_builds
    assert failure.endswith(message)


def test_a_strict_run_fails_on_an_invalid_aspect_with_nothing_emitted(tmp_path: Path):
    source = _source(
        tmp_path, "kind: TAG\nname: t\n", f"{PROFILE}rowCount: {TOO_LONG}\n", strict=True
    )
    emitted = []

    with pytest.raises(ConfigurationError, match=r"datasetProfile.*rowCount"):
        for wu in source.get_workunits():
            emitted.append(wu)

    assert emitted == []


LINEAGE = """\
kind: DATASET
platform: postgres
name: t
upstreamLineage:
  upstreams: [{dataset: {platform: postgres, name: u}}]
  fineGrainedLineages:
  - upstream: {platform: postgres, name: u, fieldPath: a}
    downstream: {platform: postgres, name: t, fieldPath: a}
    confidence: .nan
"""


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (
            f"{PROFILE}fieldProfiles:\n- {{fieldPath: a, uniqueProportion: 0.5}}\n"
            "- {fieldPath: b, uniqueProportion: .nan, nullProportion: -.inf}\n",
            "'datasetProfile': fieldProfiles[1].uniqueProportion is nan, expected a finite "
            "number; fieldProfiles[1].nullProportion is -inf, expected a finite number",
        ),
        (
            "kind: DOMAIN\nid: d\nname: D\nstructuredProperties: {score: [1, .nan]}\n",
            "'structuredProperties': properties[0].values[1] is nan, expected a finite number",
        ),
        (
            "kind: MLMODEL\nplatform: mlflow\nname: m\nhyperParameters: {rate: .inf}\n",
            "'mlModelProperties': hyperParameters.rate is inf, expected a finite number",
        ),
        (
            "kind: SERVICE\nid: s\ndisplayName: S\nmcpServer: {url: u, timeout: .inf}\n",
            "'mcpServerProperties': timeout is inf, expected a finite number",
        ),
        (
            LINEAGE,
            "'upstreamLineage': fineGrainedLineages[0].confidenceScore is nan, "
            "expected a finite number",
        ),
    ],
    ids=["profile", "structured property", "hyperparameter", "timeout", "confidence"],
)
def test_a_number_that_json_cannot_write_fails_its_document_only(
    tmp_path: Path, document: str, message: str
):
    # DataHub rejects it, with every other aspect of its batch (#350).
    source = _source(tmp_path, document, "kind: TAG\nname: last\n")

    emitted = {wu.get_urn() for wu in source.get_workunits()}

    assert emitted == {"urn:li:tag:last"}
    (failure,) = source.report.failed_builds
    assert failure.endswith(f"invalid aspect {message}")


def test_a_text_that_says_nan_or_infinity_is_emitted(tmp_path: Path):
    source = _source(tmp_path, "kind: TAG\nname: t\ndescription: NaN, Infinity\n")

    assert {wu.get_urn() for wu in source.get_workunits()} == {"urn:li:tag:t"}
    assert source.report.document_problems == []


def test_only_the_first_fields_at_fault_are_named(tmp_path: Path):
    profiles = "".join(f"- {{fieldPath: f, nullCount: {TOO_LONG}}}\n" for _ in range(100))
    source = _source(tmp_path, f"{PROFILE}fieldProfiles:\n{profiles}")

    list(source.get_workunits())

    (failure,) = source.report.failed_builds
    assert failure.count("nullCount") == 5
    assert failure.endswith("; ...")


def _patches() -> list[MetadataWorkUnit]:
    patch = DatasetPatchBuilder("urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)")
    patch.add_custom_property("a", "b")
    return [MetadataWorkUnit(id=f"patch-{i}", mcp_raw=mcp) for i, mcp in enumerate(patch.build())]


def test_a_patch_is_valid():
    patches = _patches()
    assert [type(wu.metadata) for wu in patches] == [MetadataChangeProposalClass]

    check_emitted_aspects(patches)


def test_an_invalid_patch_is_named():
    (patch,) = _patches()
    patch.metadata.changeType = "RENAME"

    with pytest.raises(ValueError, match="'datasetProperties': changeType is 'RENAME'"):
        check_emitted_aspects([patch])
