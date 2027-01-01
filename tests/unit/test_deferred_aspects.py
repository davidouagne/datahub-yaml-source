"""Deferred aspects through a sink that may deliver them before what they depend on (#201, #218)."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.run.pipeline_config import PipelineConfig
from datahub.utilities.server_config_util import RestServiceConfig

from datahub_yaml_source.server_version import supported_range
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

WARNING_TITLE = "Deferred aspects through an asynchronous sink"

LOGICAL_LAYER = """\
kind: DATASET
name: model.Patient
platform: logical
schema:
  fields:
    - fieldPath: id
      type: string
---
kind: DATASET
name: db.patient
platform: postgres
logicalParent:
  platform: logical
  name: model.Patient
schema:
  fields:
    - fieldPath: patient_id
      type: string
      logicalParent: id
"""

DEFINITION = """\
kind: STRUCTURED_PROPERTY
qualifiedName: org.example.legalBasis
cardinality: SINGLE
valueType: string
entityTypes: [schemaField]
"""
# A column assignment, no column link: only the property calls for the warning.
ASSIGNED_ON_A_COLUMN = """\
kind: DATASET
name: db.assigned
platform: postgres
schema:
  fields:
    - fieldPath: nir
      type: string
      structuredProperties:
        org.example.legalBasis: consent
"""

DEFAULT_REST = {"type": "datahub-rest", "config": {"server": "http://x"}}
NO_SINK_BLOCK = None  # the pipeline's default: datahub-rest, default mode


class _SupportedServer:
    """Stands in for DataHubGraph: a server on the floor of the supported range."""

    def __init__(self) -> None:
        (floor,) = [s for s in supported_range() if s.operator == ">="]
        version = {"acryldata/datahub": {"version": f"v{floor.version}.0"}}
        self.server_config = RestServiceConfig(
            raw_config={"datahub": {"serverEnv": "core"}, "versions": version}
        )


def _source(
    tmp_path: Path,
    sink: dict | None,
    yaml: str = LOGICAL_LAYER,
    *,
    with_pipeline_config: bool = True,
    strict_version: bool = False,
    dry_run: bool = False,
    preview: bool = False,
) -> YamlSource:
    (tmp_path / "models.yml").write_text(yaml)
    pipeline: dict = {"source": {"type": "yaml", "config": {"path": "."}}}
    if sink is not None:
        pipeline["sink"] = sink
    ctx = PipelineContext(
        run_id="t",
        pipeline_config=PipelineConfig.model_validate(pipeline) if with_pipeline_config else None,
        dry_run=dry_run,
        preview_mode=preview,
    )
    if strict_version:
        # Set after construction: PipelineContext reads more of a graph than this fake has.
        ctx.graph = _SupportedServer()  # type: ignore[assignment]
    # Runs with no Commit wait (ADR-0009), the case this warning is about: the
    # wait itself is covered in test_commit_wait.py.
    config = YamlSourceConfig(
        path=str(tmp_path),
        check_credentials=False,
        strict_version=strict_version,
        commit_wait_seconds=0,
        fail_on_unresolved_reference=False,
    )
    return YamlSource(config, ctx)


def _warning_titles(source: YamlSource) -> list[str]:
    return [w.title for w in source.get_report().warnings if w.title is not None]


@pytest.mark.parametrize(
    "sink",
    [
        DEFAULT_REST,
        NO_SINK_BLOCK,
        {"type": "datahub-rest", "config": {"server": "http://x", "mode": "ASYNC_BATCH"}},
        {"type": "datahub-rest", "config": {"server": "http://x", "mode": "ASYNC"}},
        {"type": "datahub-rest", "config": {"server": "http://x", "mode": "async"}},
        {"type": "datahub-kafka", "config": {"connection": {"bootstrap": "x:9092"}}},
    ],
)
def test_column_links_through_a_sink_that_may_reorder_writes_are_warned_about(
    tmp_path: Path, sink: dict | None
):
    source = _source(tmp_path, sink)

    list(source.get_workunits())

    assert _warning_titles(source).count(WARNING_TITLE) == 1


@pytest.mark.parametrize(
    "sink",
    [
        {"type": "datahub-rest", "config": {"server": "http://x", "mode": "SYNC"}},
        {"type": "file", "config": {"filename": "out.json"}},
        {"type": "console"},
    ],
)
def test_column_links_through_a_sink_writing_in_emission_order_are_not_warned_about(
    tmp_path: Path, sink: dict
):
    source = _source(tmp_path, sink)

    list(source.get_workunits())

    assert WARNING_TITLE not in _warning_titles(source)


def test_a_run_without_pipeline_config_is_not_warned_about(tmp_path: Path):
    source = _source(tmp_path, DEFAULT_REST, with_pipeline_config=False)

    list(source.get_workunits())

    assert WARNING_TITLE not in _warning_titles(source)


def test_dataset_level_links_alone_are_not_warned_about(tmp_path: Path):
    source = _source(tmp_path, DEFAULT_REST, LOGICAL_LAYER.replace("      logicalParent: id\n", ""))

    list(source.get_workunits())

    assert WARNING_TITLE not in _warning_titles(source)


def test_column_links_without_a_dataset_level_link_are_not_warned_about(tmp_path: Path):
    # The builder skips them: nothing reaches the sink.
    yaml = LOGICAL_LAYER.replace("logicalParent:\n  platform: logical\n  name: model.Patient\n", "")
    source = _source(tmp_path, DEFAULT_REST, yaml)

    list(source.get_workunits())

    assert WARNING_TITLE not in _warning_titles(source)


@pytest.mark.parametrize("preview", [False, True], ids=["normal run", "preview"])
def test_strict_version_refuses_column_links_through_an_async_sink_before_any_emit(
    tmp_path: Path, preview: bool
):
    source = _source(tmp_path, DEFAULT_REST, strict_version=True, preview=preview)
    workunits = iter(source.get_workunits())

    with pytest.raises(ConfigurationError, match="mode: SYNC"):
        next(workunits)


def test_strict_version_lets_column_links_through_a_sync_sink(tmp_path: Path):
    sync = {"type": "datahub-rest", "config": {"server": "http://x", "mode": "SYNC"}}
    source = _source(tmp_path, sync, strict_version=True)

    assert list(source.get_workunits())


@pytest.mark.parametrize("preview", [False, True], ids=["dry run", "dry run and preview"])
@pytest.mark.parametrize(
    "yaml",
    [LOGICAL_LAYER, ASSIGNED_ON_A_COLUMN + "---\n" + DEFINITION],
    ids=["column links", "defined and assigned property"],
)
def test_a_dry_run_warns_but_never_fails(tmp_path: Path, preview: bool, yaml: str):
    # A dry run checks the recipe: it shows the problem, under strict_version
    # too, without failing over writes it doesn't make.
    source = _source(
        tmp_path, DEFAULT_REST, yaml, strict_version=True, dry_run=True, preview=preview
    )

    list(source.get_workunits())

    assert _warning_titles(source).count(WARNING_TITLE) == 1


def test_a_property_both_defined_and_assigned_in_the_run_is_warned_about(tmp_path: Path):
    source = _source(tmp_path, DEFAULT_REST, ASSIGNED_ON_A_COLUMN + "---\n" + DEFINITION)

    list(source.get_workunits())

    (warning,) = [w for w in source.get_report().warnings if w.title == WARNING_TITLE]
    assert "org.example.legalBasis" in str(warning)


def test_column_links_and_properties_are_named_together(tmp_path: Path):
    yaml = LOGICAL_LAYER + "---\n" + ASSIGNED_ON_A_COLUMN + "---\n" + DEFINITION
    source = _source(tmp_path, DEFAULT_REST, yaml)

    list(source.get_workunits())

    (warning,) = [w for w in source.get_report().warnings if w.title == WARNING_TITLE]
    assert "db.patient" in str(warning)
    assert "org.example.legalBasis" in str(warning)


def test_a_property_assigned_but_defined_elsewhere_is_not_warned_about(tmp_path: Path):
    source = _source(tmp_path, DEFAULT_REST, ASSIGNED_ON_A_COLUMN)

    list(source.get_workunits())

    assert WARNING_TITLE not in _warning_titles(source)


def test_strict_version_refuses_a_defined_and_assigned_property_through_an_async_sink(
    tmp_path: Path,
):
    yaml = ASSIGNED_ON_A_COLUMN + "---\n" + DEFINITION
    source = _source(tmp_path, DEFAULT_REST, yaml, strict_version=True)

    with pytest.raises(ConfigurationError, match=r"org\.example\.legalBasis"):
        next(iter(source.get_workunits()))
