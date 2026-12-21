"""Column-level logicalParent through a sink that may deliver them before their schemas (#201)."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.run.pipeline_config import PipelineConfig
from datahub.utilities.server_config_util import RestServiceConfig

from datahub_yaml_source.server_version import supported_range
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

WARNING_TITLE = "Column logicalParent through an asynchronous sink"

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


DEFAULT_REST = {"type": "datahub-rest", "config": {"server": "http://x"}}
NO_SINK_BLOCK = None  # the pipeline's default: datahub-rest, default mode


class _SupportedServer:
    """Stands in for DataHubGraph: a server on the floor of the supported range."""

    def __init__(self) -> None:
        (floor,) = [s for s in supported_range() if s.operator == ">="]
        version = {"acryldata/datahub": {"version": f"v{floor.version}"}}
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
    # Runs with no Schema wait (ADR-0009), the case this warning is about: the
    # wait itself is covered in test_schema_wait.py.
    config = YamlSourceConfig(
        path=str(tmp_path),
        check_credentials=False,
        strict_version=strict_version,
        logical_parent_wait_seconds=0,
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


def test_strict_version_refuses_column_links_through_an_async_sink_before_any_emit(
    tmp_path: Path,
):
    source = _source(tmp_path, DEFAULT_REST, strict_version=True)
    workunits = iter(source.get_workunits())

    with pytest.raises(ConfigurationError, match="mode: SYNC"):
        next(workunits)


def test_strict_version_lets_column_links_through_a_sync_sink(tmp_path: Path):
    sync = {"type": "datahub-rest", "config": {"server": "http://x", "mode": "SYNC"}}
    source = _source(tmp_path, sync, strict_version=True)

    assert list(source.get_workunits())


@pytest.mark.parametrize("mode", ["dry_run", "preview"])
def test_a_run_that_writes_nothing_warns_but_never_fails(tmp_path: Path, mode: str):
    # A dry run or a preview checks the recipe: it shows the problem, under
    # strict_version too, without failing over writes it doesn't make.
    source = _source(tmp_path, DEFAULT_REST, strict_version=True, **{mode: True})

    list(source.get_workunits())

    assert _warning_titles(source).count(WARNING_TITLE) == 1
