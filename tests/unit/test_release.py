"""Frozen dataset versions on a release run (`release_version`).

Seams: the `add_frozen_versions` processor fed hand-made workunits, the
config validation, and one run through `YamlSource.get_workunits()`.
"""

import json
from pathlib import Path

import pytest
from datahub.emitter.mce_builder import make_dataset_urn, make_schema_field_urn
from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    ContainerClass,
    DatasetPropertiesClass,
    EdgeClass,
    LogicalParentClass,
    StatusClass,
    UpstreamClass,
    UpstreamLineageClass,
    VersionPropertiesClass,
)
from pydantic import ValidationError

from datahub_yaml_source.release import (
    CURRENT_SORT_ID,
    STEP_ASIDE_SORT_ID,
    _release_sort_id,
    add_frozen_versions,
    frozen_dataset_urn,
    version_set_urn,
)
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

VIEW = make_dataset_urn("oracle", "orbis.meda.patient")
MODEL = make_dataset_urn("logical", "meda.Patient")
TABLE = make_dataset_urn("oracle", "orbis.os_kern.natperson")
ELSEWHERE = make_dataset_urn("oracle", "orbis.other.not_declared")
CONTAINER = "urn:li:container:abc"


def _wu(urn: str, aspect: object) -> MetadataWorkUnit:
    return MetadataChangeProposalWrapper(entityUrn=urn, aspect=aspect).as_workunit()  # type: ignore[arg-type]


def _by_urn_and_aspect(wus: list[MetadataWorkUnit]) -> dict[tuple[str, str], object]:
    return {(wu.get_urn(), wu.metadata.aspectName): wu.metadata.aspect for wu in wus}  # type: ignore[union-attr]


def _release(stream: list[MetadataWorkUnit], version: str = "1.2.0") -> list[MetadataWorkUnit]:
    return list(add_frozen_versions(stream, [VIEW, MODEL, TABLE], version, "courante"))


def test_frozen_urn_suffixes_the_dataset_name_and_keeps_platform_and_env():
    assert frozen_dataset_urn(VIEW, "1.2.0") == make_dataset_urn(
        "oracle", "orbis.meda.patient@1.2.0"
    )


def test_version_set_urn_is_derived_from_the_dataset_urn_alone():
    assert version_set_urn(VIEW) == version_set_urn(VIEW)
    assert version_set_urn(VIEW) != version_set_urn(MODEL)
    assert version_set_urn(VIEW).startswith("urn:li:versionSet:(")


def test_release_sort_ids_sort_in_release_order_below_the_current_version():
    ids = [_release_sort_id(v) for v in ("1.9.0", "1.10.0", "2.0.0", "10.0.0")]
    assert ids == sorted(ids)
    assert all(STEP_ASIDE_SORT_ID < i < CURRENT_SORT_ID for i in ids)


def test_original_workunits_pass_through_unchanged_and_in_order():
    stream = [
        _wu(CONTAINER, DatasetPropertiesClass(name="not a dataset")),
        _wu(VIEW, DatasetPropertiesClass(name="patient")),
    ]

    emitted = _release(stream)

    assert [wu for wu in emitted if wu in stream] == stream


def test_each_declared_dataset_gets_a_frozen_copy_with_references_to_the_same_release():
    view_column = make_schema_field_urn(VIEW, "id")
    model_column = make_schema_field_urn(MODEL, "id")
    stream = [
        _wu(VIEW, DatasetPropertiesClass(name="patient")),
        _wu(VIEW, LogicalParentClass(parent=EdgeClass(destinationUrn=MODEL))),
        _wu(VIEW, ContainerClass(container=CONTAINER)),
        _wu(
            VIEW,
            UpstreamLineageClass(
                upstreams=[
                    UpstreamClass(dataset=TABLE, type="TRANSFORMED"),
                    UpstreamClass(dataset=ELSEWHERE, type="TRANSFORMED"),
                ]
            ),
        ),
        _wu(view_column, LogicalParentClass(parent=EdgeClass(destinationUrn=model_column))),
    ]

    emitted = _by_urn_and_aspect(_release(stream))

    frozen_view = frozen_dataset_urn(VIEW, "1.2.0")
    frozen_model = frozen_dataset_urn(MODEL, "1.2.0")
    assert emitted[(frozen_view, "datasetProperties")].name == "patient"  # type: ignore[attr-defined]
    assert emitted[(frozen_view, "logicalParent")].parent.destinationUrn == frozen_model  # type: ignore[attr-defined]
    # Not a dataset: the frozen version stays in the current container.
    assert emitted[(frozen_view, "container")].container == CONTAINER  # type: ignore[attr-defined]
    upstreams = emitted[(frozen_view, "upstreamLineage")].upstreams  # type: ignore[attr-defined]
    # A dataset the run doesn't declare has no frozen version to point at.
    assert [u.dataset for u in upstreams] == [frozen_dataset_urn(TABLE, "1.2.0"), ELSEWHERE]
    frozen_column = make_schema_field_urn(frozen_view, "id")
    assert emitted[(frozen_column, "logicalParent")].parent.destinationUrn == (  # type: ignore[attr-defined]
        make_schema_field_urn(frozen_model, "id")
    )


def test_frozen_copy_follows_its_original_so_emission_order_holds():
    stream = [
        _wu(VIEW, DatasetPropertiesClass(name="patient")),
        _wu(MODEL, DatasetPropertiesClass(name="Patient")),
    ]

    urns = [
        wu.get_urn() for wu in _release(stream) if wu.metadata.aspectName == "datasetProperties"
    ]  # type: ignore[union-attr]

    assert urns == [
        VIEW,
        frozen_dataset_urn(VIEW, "1.2.0"),
        MODEL,
        frozen_dataset_urn(MODEL, "1.2.0"),
    ]


def test_dataset_and_frozen_version_share_one_version_set_once_per_dataset():
    stream = [
        _wu(VIEW, DatasetPropertiesClass(name="patient")),
        _wu(VIEW, ContainerClass(container=CONTAINER)),
        _wu(make_schema_field_urn(VIEW, "id"), LogicalParentClass()),
    ]

    emitted = _release(stream)

    versions = [wu for wu in emitted if wu.metadata.aspectName == "versionProperties"]  # type: ignore[union-attr]
    # The current version steps aside, the frozen version is written, the
    # current version takes the latest place back (see the module docstring).
    assert [(wu.get_urn(), wu.metadata.aspect.sortId) for wu in versions] == [  # type: ignore[union-attr]
        (VIEW, STEP_ASIDE_SORT_ID),
        (frozen_dataset_urn(VIEW, "1.2.0"), _release_sort_id("1.2.0")),
        (VIEW, CURRENT_SORT_ID),
    ]
    assert len({wu.id for wu in emitted}) == len(emitted)
    by_urn: dict[str, VersionPropertiesClass] = {
        wu.get_urn(): wu.metadata.aspect  # type: ignore[union-attr,misc]
        for wu in versions
    }
    current, frozen = by_urn[VIEW], by_urn[frozen_dataset_urn(VIEW, "1.2.0")]
    assert current.versionSet == frozen.versionSet == version_set_urn(VIEW)
    assert (current.version.versionTag, current.sortId) == ("courante", CURRENT_SORT_ID)
    assert (frozen.version.versionTag, frozen.sortId) == ("1.2.0", _release_sort_id("1.2.0"))
    assert current.isLatest is None and frozen.isLatest is None  # computed by the server


def test_frozen_columns_are_hidden_from_search_but_keep_their_logical_parent():
    column = make_schema_field_urn(VIEW, "id")
    stream = [
        _wu(column, StatusClass(removed=False)),
        _wu(
            column,
            LogicalParentClass(parent=EdgeClass(destinationUrn=make_schema_field_urn(MODEL, "id"))),
        ),
    ]

    emitted = _release(stream)

    frozen_column = make_schema_field_urn(frozen_dataset_urn(VIEW, "1.2.0"), "id")
    statuses = [
        wu.metadata.aspect.removed  # type: ignore[union-attr]
        for wu in emitted
        if wu.get_urn() == frozen_column and wu.metadata.aspectName == "status"  # type: ignore[union-attr]
    ]
    assert statuses == [True]
    assert (frozen_column, "logicalParent") in _by_urn_and_aspect(emitted)
    assert _by_urn_and_aspect(emitted)[(column, "status")].removed is False  # type: ignore[attr-defined]


def test_entities_not_owned_by_a_declared_dataset_are_not_frozen():
    stream = [
        _wu(CONTAINER, ContainerClass(container="urn:li:container:parent")),
        _wu(ELSEWHERE, DatasetPropertiesClass(name="x")),
    ]

    assert _release(stream) == stream


@pytest.mark.parametrize("version", ["v1.2.0", "1.2", "1.2.0-rc1", ""])
def test_release_version_must_be_x_y_z(tmp_path: Path, version: str):
    with pytest.raises(ValidationError, match=r"X\.Y\.Z"):
        YamlSourceConfig(path=str(tmp_path), release_version=version)


def test_release_version_refuses_enabled_stateful_ingestion(tmp_path: Path):
    with pytest.raises(ValidationError, match="stateful_ingestion"):
        YamlSourceConfig(
            path=str(tmp_path),
            release_version="1.0.0",
            stateful_ingestion={"enabled": True},
        )


def test_release_run_freezes_declared_datasets(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: DATASET\nplatform: logical\nname: meda.Patient\n"
        "---\n"
        "kind: DATASET\nplatform: oracle\nname: orbis.meda.patient\n"
        "logicalParent:\n  platform: logical\n  name: meda.Patient\n"
        "---\n"
        "kind: TAG\nname: pii\n"
    )
    config = YamlSourceConfig(path=str(tmp_path), release_version="1.0.0")
    source = YamlSource(config, PipelineContext(run_id="test-run"))

    emitted = _by_urn_and_aspect(list(source.get_workunits()))

    frozen_view = frozen_dataset_urn(VIEW, "1.0.0")
    assert emitted[(frozen_view, "logicalParent")].parent.destinationUrn == (  # type: ignore[attr-defined]
        frozen_dataset_urn(MODEL, "1.0.0")
    )
    assert emitted[(VIEW, "versionProperties")].version.versionTag == "current"  # type: ignore[attr-defined]
    assert (frozen_view, "status") in emitted
    assert not any("tag:pii@" in urn for urn, _ in emitted)


def test_normal_run_emits_no_version(tmp_path: Path):
    (tmp_path / "assets.yml").write_text("kind: DATASET\nplatform: logical\nname: meda.Patient\n")
    source = YamlSource(YamlSourceConfig(path=str(tmp_path)), PipelineContext(run_id="test-run"))

    aspects = [json.dumps(wu.metadata.aspectName) for wu in source.get_workunits()]  # type: ignore[union-attr]

    assert '"versionProperties"' not in aspects
