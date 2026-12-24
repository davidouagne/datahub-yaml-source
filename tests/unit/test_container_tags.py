"""The tags of a CONTAINER are emitted and checked like those of a DATASET (#258).
Seam: `YamlSource.get_workunits_internal`."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

DECLARED_TAGS = "kind: TAG\nname: pii\n---\nkind: TAG\nname: urgent\n---\nkind: TAG\nname: 'a,b'\n"
DATASET = "kind: DATASET\nplatform: postgres\nname: t\n"
CONTAINER = "kind: CONTAINER\nplatform: postgres\ndatabase: d\nname: c\n"


def _source(tmp_path: Path, *documents: str, strict: bool = False) -> YamlSource:
    (tmp_path / "documents.yml").write_text("---\n".join(documents))
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _global_tags(source: YamlSource, entity_type: str) -> list[list[str]]:
    """The tag URNs of each `globalTags` emitted for this type of entity."""
    return [
        [tag.tag for tag in wu.metadata.aspect.tags]
        for wu in source.get_workunits_internal()
        if wu.metadata.aspectName == "globalTags"
        and wu.get_urn().startswith(f"urn:li:{entity_type}:")
    ]


@pytest.mark.parametrize(
    ("document", "entity_type"), [(CONTAINER, "container"), (DATASET, "dataset")]
)
def test_tags_are_emitted_once_as_urns_in_the_order_written(
    tmp_path: Path, document: str, entity_type: str
):
    source = _source(
        tmp_path, DECLARED_TAGS, document + "tags: [urgent, 'urn:li:tag:pii', 'a,b']\n"
    )

    assert _global_tags(source, entity_type) == [
        ["urn:li:tag:urgent", "urn:li:tag:pii", "urn:li:tag:a%2Cb"]
    ]
    assert source.report.document_problems == []


def test_a_container_without_tags_emits_none(tmp_path: Path):
    assert _global_tags(_source(tmp_path, CONTAINER), "container") == []


def test_an_undeclared_container_tag_is_reported_and_emitted(tmp_path: Path):
    source = _source(tmp_path, CONTAINER + "tags: [gone]\n")

    assert _global_tags(source, "container") == [["urn:li:tag:gone"]]
    assert source.report.document_problems == ["CONTAINER 'c' references undeclared tag 'gone'"]


def test_an_undeclared_container_tag_fails_a_strict_run(tmp_path: Path):
    source = _source(tmp_path, CONTAINER + "tags: [gone]\n", strict=True)

    with pytest.raises(ConfigurationError, match="undeclared tag 'gone'"):
        list(source.get_workunits_internal())


def test_an_empty_container_tag_fails_only_its_own_document(tmp_path: Path):
    source = _source(tmp_path, CONTAINER + "tags: ['']\n", DATASET)

    urns = {wu.get_urn() for wu in source.get_workunits_internal()}

    assert urns == {"urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)"}
    (failure,) = source.report.failed_builds
    assert failure.startswith("CONTAINER 'c'")
