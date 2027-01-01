"""Frozen dataset versions on a release run (`release_version`; issue #206).

Seams: the `add_frozen_versions` stream wrapper fed hand-made workunits, the
config validation, the sink check, and runs through `YamlSource.get_workunits()`.
"""

from itertools import groupby
from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.emitter.mce_builder import make_dataset_urn, make_schema_field_urn
from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.api.source import SourceReport
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.ingestion.run.pipeline_config import PipelineConfig
from datahub.metadata.schema_classes import (
    BrowsePathEntryClass,
    BrowsePathsV2Class,
    ContainerClass,
    DatasetPropertiesClass,
    EdgeClass,
    FineGrainedLineageClass,
    LogicalParentClass,
    OtherSchemaClass,
    SchemaFieldClass,
    SchemaFieldDataTypeClass,
    SchemaMetadataClass,
    StatusClass,
    StringTypeClass,
    UpstreamClass,
    UpstreamLineageClass,
    VersionPropertiesClass,
    VersionTagClass,
)
from in_memory_catalog import InMemoryCatalog, InMemoryGraph
from pydantic import ValidationError

from datahub_yaml_source.delivery import Delivery, read_delivery
from datahub_yaml_source.release import (
    CURRENT_SORT_ID,
    FROZEN_VERSION_CHECK_WARNING_TITLE,
    STEP_ASIDE_SORT_ID,
    UNFROZEN_WARNING_TITLE,
    FrozenVersionCheck,
    Release,
    add_frozen_versions,
    check_release_delivery,
    frozen_dataset_urn,
    release_sort_id,
    version_set_urn,
)
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig
from datahub_yaml_source.yaml_source_report import YamlSourceReport

VIEW = make_dataset_urn("oracle", "orbis.meda.patient")
MODEL = make_dataset_urn("logical", "meda.Patient")
TABLE = make_dataset_urn("oracle", "orbis.os_kern.natperson")
ELSEWHERE = make_dataset_urn("oracle", "orbis.other.not_declared")
CONTAINER = "urn:li:container:abc"


def _wu(urn: str, aspect: object) -> MetadataWorkUnit:
    return MetadataChangeProposalWrapper(entityUrn=urn, aspect=aspect).as_workunit()  # type: ignore[arg-type]


def _by_urn_and_aspect(wus: list[MetadataWorkUnit]) -> dict[tuple[str, str], object]:
    return {(wu.get_urn(), wu.metadata.aspectName): wu.metadata.aspect for wu in wus}  # type: ignore[union-attr]


def _release(
    stream: list[MetadataWorkUnit],
    version: str = "1.2.0",
    report: SourceReport | None = None,
    declared: tuple[str, ...] = (VIEW, MODEL, TABLE),
) -> list[MetadataWorkUnit]:
    return list(
        add_frozen_versions(
            stream, list(declared), Release(version, "courante"), report or SourceReport()
        )
    )


def test_frozen_urn_suffixes_the_dataset_name_and_keeps_platform_and_env():
    assert frozen_dataset_urn(VIEW, "1.2.0") == make_dataset_urn(
        "oracle", "orbis.meda.patient@1.2.0"
    )


def test_version_set_urn_is_derived_from_the_dataset_urn_alone():
    assert version_set_urn(VIEW) == version_set_urn(VIEW)
    assert version_set_urn(VIEW) != version_set_urn(MODEL)
    assert version_set_urn(VIEW).startswith("urn:li:versionSet:(")


def test_release_sort_ids_sort_in_release_order_below_the_current_version():
    ids = [release_sort_id(v) for v in ("1.9.0", "1.10.0", "2.0.0", "10.0.0")]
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


def test_the_aspects_sent_together_stay_together_in_the_dataset_and_its_frozen_version():
    # DataHub computes a browse path from the consecutive aspects of one URN (#365).
    first = [
        _wu(VIEW, DatasetPropertiesClass(name="patient")),
        _wu(VIEW, ContainerClass(container=CONTAINER)),
        _wu(VIEW, BrowsePathsV2Class(path=[BrowsePathEntryClass(id="a")])),
    ]
    column = make_schema_field_urn(VIEW, "id")
    stream = [*first, _wu(column, LogicalParentClass()), _wu(VIEW, StatusClass(removed=False))]

    emitted = _release(stream)

    runs = [
        (urn, [wu.metadata.aspectName for wu in run])  # type: ignore[union-attr]
        for urn, run in groupby(emitted, key=MetadataWorkUnit.get_urn)
    ]
    together = ["datasetProperties", "container", "browsePathsV2"]
    frozen = frozen_dataset_urn(VIEW, "1.2.0")
    assert runs[:2] == [(VIEW, together), (frozen, together)]
    # A later aspect isn't brought forward: the order of the stream holds.
    assert runs[-2:] == [(VIEW, ["status"]), (frozen, ["status"])]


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
        (frozen_dataset_urn(VIEW, "1.2.0"), release_sort_id("1.2.0")),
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
    assert (frozen.version.versionTag, frozen.sortId) == ("1.2.0", release_sort_id("1.2.0"))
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


def test_every_frozen_column_the_run_names_is_hidden_not_only_emitted_ones():
    stream = [
        _wu(
            MODEL,
            SchemaMetadataClass(
                schemaName="m",
                platform="urn:li:dataPlatform:logical",
                version=0,
                hash="",
                platformSchema=OtherSchemaClass(rawSchema=""),
                fields=[
                    SchemaFieldClass(
                        fieldPath="id",
                        type=SchemaFieldDataTypeClass(StringTypeClass()),
                        nativeDataType="string",
                    )
                ],
            ),
        ),
        _wu(
            MODEL,
            UpstreamLineageClass(
                upstreams=[UpstreamClass(dataset=VIEW, type="VIEW")],
                fineGrainedLineages=[
                    FineGrainedLineageClass(
                        upstreamType="FIELD_SET",
                        downstreamType="FIELD",
                        upstreams=[make_schema_field_urn(VIEW, "id")],
                        downstreams=[make_schema_field_urn(MODEL, "id")],
                    )
                ],
            ),
        ),
    ]

    emitted = _release(stream)

    hidden = {
        wu.get_urn()
        for wu in emitted
        if wu.metadata.aspectName == "status" and wu.metadata.aspect.removed  # type: ignore[union-attr]
    }
    assert hidden == {
        make_schema_field_urn(frozen_dataset_urn(MODEL, "1.2.0"), "id"),
        make_schema_field_urn(frozen_dataset_urn(VIEW, "1.2.0"), "id"),
    }


def test_entities_not_owned_by_a_declared_dataset_are_not_frozen():
    stream = [
        _wu(CONTAINER, ContainerClass(container="urn:li:container:parent")),
        _wu(ELSEWHERE, DatasetPropertiesClass(name="x")),
    ]

    assert _release(stream) == stream


@pytest.mark.parametrize(
    "version", ["v1.2.0", "1.2", "1.2.0-rc1", "", "01.2.0", "1.2.0\n", "\u0661.2.0"]
)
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


FIXTURE = Path(__file__).parents[1] / "integration" / "yaml_source" / "resources"


def _browse_paths(**config: str) -> dict[str, list[list[str]]]:
    source = YamlSource(
        YamlSourceConfig(path=str(FIXTURE), **config),  # type: ignore[arg-type]
        PipelineContext(run_id="test-run"),
    )
    paths: dict[str, list[list[str]]] = {}
    for wu in source.get_workunits():
        aspect = wu.get_aspect_of_type(BrowsePathsV2Class)
        if aspect is not None:
            paths.setdefault(wu.get_urn(), []).append([entry.id for entry in aspect.path])
    return paths


def test_a_release_run_gives_a_dataset_and_its_frozen_version_the_path_of_a_normal_run():
    normal = _browse_paths()
    datasets = {urn: path for urn, path in normal.items() if urn.startswith("urn:li:dataset:")}
    assert any(len(path[0]) > 1 for path in datasets.values())

    frozen = {frozen_dataset_urn(urn, "1.0.0"): path for urn, path in datasets.items()}

    assert _browse_paths(release_version="1.0.0") == normal | frozen


def test_normal_run_emits_no_version(tmp_path: Path):
    (tmp_path / "assets.yml").write_text("kind: DATASET\nplatform: logical\nname: meda.Patient\n")
    source = YamlSource(YamlSourceConfig(path=str(tmp_path)), PipelineContext(run_id="test-run"))

    aspects = [wu.metadata.aspectName for wu in source.get_workunits()]  # type: ignore[union-attr]

    assert "versionProperties" not in aspects


def test_only_urn_values_are_rewritten_free_text_is_copied_as_is():
    accented = make_dataset_urn("oracle", "orbis.meda.séjour")
    text = f"Read from {TABLE}."
    stream = [
        _wu(
            VIEW,
            DatasetPropertiesClass(
                name="patient", description=text, customProperties={"src": TABLE}
            ),
        ),
        _wu(VIEW, UpstreamLineageClass(upstreams=[UpstreamClass(dataset=accented, type="VIEW")])),
    ]

    emitted = _by_urn_and_aspect(_release(stream, declared=(VIEW, TABLE, accented)))

    frozen_view = frozen_dataset_urn(VIEW, "1.2.0")
    props = emitted[(frozen_view, "datasetProperties")]
    assert props.description == text  # type: ignore[attr-defined]
    assert props.customProperties == {"src": frozen_dataset_urn(TABLE, "1.2.0")}  # type: ignore[attr-defined]
    upstream = emitted[(frozen_view, "upstreamLineage")].upstreams[0].dataset  # type: ignore[attr-defined]
    assert upstream == frozen_dataset_urn(accented, "1.2.0")


def test_a_declared_dataset_that_emits_nothing_is_reported():
    report = SourceReport()

    _release([_wu(VIEW, DatasetPropertiesClass(name="patient"))], report=report)

    # One aggregated entry (same title and message), one context per dataset.
    warnings = [str(w) for w in report.warnings]
    assert len(warnings) == 1
    assert UNFROZEN_WARNING_TITLE in warnings[0]
    assert MODEL in warnings[0] and TABLE in warnings[0] and VIEW not in warnings[0]


def _pipeline(sink: dict | None) -> PipelineConfig:
    config: dict = {"source": {"type": "yaml", "config": {"path": "."}}}
    if sink is not None:
        config["sink"] = sink
    return PipelineConfig.model_validate(config)


def _delivery(pipeline_config: PipelineConfig | None) -> Delivery:
    ctx = PipelineContext(run_id="t", pipeline_config=pipeline_config)
    return read_delivery(ctx, commit_wait_seconds=120)


@pytest.mark.parametrize(
    "sink",
    [
        {"type": "datahub-rest", "config": {"server": "http://x", "mode": "SYNC"}},
        {"type": "datahub-rest", "config": {"server": "http://x", "mode": "sync"}},
        {"type": "file", "config": {"filename": "out.json"}},
        {"type": "console"},
    ],
)
def test_release_sink_writing_in_emission_order_is_accepted(sink: dict):
    check_release_delivery(_delivery(_pipeline(sink)))
    check_release_delivery(_delivery(None))


@pytest.mark.parametrize(
    "sink",
    [
        None,
        {"type": "datahub-rest", "config": {"server": "http://x"}},
        {"type": "datahub-rest", "config": {"server": "http://x", "mode": "ASYNC_BATCH"}},
        {"type": "datahub-kafka", "config": {"connection": {"bootstrap": "x:9092"}}},
    ],
)
def test_release_sink_that_may_reorder_writes_is_refused(sink: dict | None):
    with pytest.raises(ConfigurationError, match="mode: SYNC"):
        check_release_delivery(_delivery(_pipeline(sink)))


VERSION_SET = "urn:li:versionSet:(x,dataset)"


def _versions(is_latest: bool | None) -> list[VersionPropertiesClass]:
    return [
        VersionPropertiesClass(
            versionSet=VERSION_SET,
            version=VersionTagClass(versionTag="v"),
            sortId="x",
            isLatest=is_latest,
        )
    ]


FROZEN = frozen_dataset_urn(VIEW, "1.2.0")


def _version_writes(server: InMemoryCatalog, report: YamlSourceReport | None = None) -> list[str]:
    report = report or YamlSourceReport()
    return [
        wu.get_urn()
        for wu in add_frozen_versions(
            [_wu(VIEW, DatasetPropertiesClass(name="patient"))],
            [VIEW],
            Release("1.2.0", "courante"),
            report,
            FrozenVersionCheck(server, report),
        )
        if wu.metadata.aspectName == "versionProperties"  # type: ignore[union-attr]
    ]


def test_a_new_frozen_version_gets_its_versions_written():
    server = InMemoryCatalog()

    assert _version_writes(server) == [VIEW, FROZEN, VIEW]
    assert server.unlinked == []


def test_a_settled_frozen_version_is_not_written_again():
    # A release run again: its frozen versions already have isLatest false.
    server = InMemoryCatalog({FROZEN: _versions(False)})

    assert _version_writes(server) == []
    assert server.unlinked == []


@pytest.mark.parametrize("is_latest", [True, None])
def test_a_frozen_version_search_would_show_is_unlinked_then_written_again(is_latest: bool | None):
    server = InMemoryCatalog({FROZEN: _versions(is_latest)})

    assert _version_writes(server) == [VIEW, FROZEN, VIEW]
    # With the version set the read returned: no second read.
    assert server.unlinked == [(FROZEN, VERSION_SET)]
    assert server.reads == [FROZEN]


def test_settled_and_repaired_versions_are_counted_on_the_report_as_they_happen():
    report = YamlSourceReport()
    server = InMemoryCatalog({FROZEN: _versions(True), VIEW: _versions(False)})
    check = FrozenVersionCheck(server, report)

    assert check.must_write(FROZEN) is True
    assert (report.release_versions_settled, report.release_versions_repaired) == (0, 1)
    assert check.must_write(VIEW) is False
    assert (report.release_versions_settled, report.release_versions_repaired) == (1, 1)


def test_a_release_run_to_a_server_reads_and_to_a_file_does_not(tmp_path: Path):
    def source(sink: dict, dry_run: bool = False) -> YamlSource:
        ctx = PipelineContext(
            run_id="t",
            graph=InMemoryGraph(InMemoryCatalog()),  # type: ignore[arg-type]
            pipeline_config=_pipeline(sink),
            dry_run=dry_run,
        )
        config = YamlSourceConfig(
            path=str(tmp_path), release_version="1.0.0", check_credentials=False
        )
        return YamlSource(config, ctx)

    rest = {"type": "datahub-rest", "config": {"server": "http://x", "mode": "SYNC"}}
    assert source(rest).frozen_version_check
    assert source({"type": "file", "config": {"filename": "o.json"}}).frozen_version_check is None
    # A dry run writes nothing: it reads and unlinks nothing either.
    assert source(rest, dry_run=True).frozen_version_check is None


@pytest.mark.parametrize("fails", ["read", "unlink"])
def test_a_server_failure_is_a_warning_and_the_versions_are_written(fails: str):
    report = YamlSourceReport()

    server = InMemoryCatalog({FROZEN: _versions(True)}, failing={fails})

    writes = _version_writes(server, report)

    assert writes == [VIEW, FROZEN, VIEW]
    assert [w.title for w in report.warnings] == [FROZEN_VERSION_CHECK_WARNING_TITLE]
    assert server.unlinked == []
    assert report.release_versions_repaired == 0
