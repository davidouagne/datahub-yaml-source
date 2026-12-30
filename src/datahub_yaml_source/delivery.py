"""How a run delivers its writes: whether it makes any, in what order, and what it may ask
the server about them.

`read_delivery` is the only place that reads the run's sink and its dry run and preview
modes. Each answer of `Delivery` holds whatever the caller has checked before: one that
gives a server to read already takes the sink and the modes into account.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datahub.ingestion.api.common import PipelineContext
    from datahub.ingestion.graph.client import DataHubGraph
    from datahub.ingestion.run.pipeline_config import PipelineConfig

_REST = "datahub-rest"
_KAFKA = "datahub-kafka"
_DEFAULT_MODE = "ASYNC_BATCH"


@dataclass(frozen=True)
class _Sink:
    """The run's sink as its recipe declares it.

    `mode` is the `datahub-rest` mode, upper-cased; None for any other sink.
    """

    type: str
    mode: str | None = None

    @property
    def may_reorder_writes(self) -> bool:
        """`datahub-rest` batches by URN by default (`ASYNC_BATCH`), with no order across
        URNs; any mode but `SYNC`, unknown ones included, gives no order guarantee.
        `datahub-kafka` partitions by URN. File and console sinks keep the emission order.
        """
        return self.type == _KAFKA or (self.type == _REST and self.mode != "SYNC")

    def __str__(self) -> str:
        return f"sink: {self.type}" + (f", mode: {self.mode}" if self.mode is not None else "")


@dataclass(frozen=True)
class Delivery:
    """The delivery of one run."""

    sink_description: str
    """The sink and its mode, for messages."""
    writes: bool
    """Whether this run sends anything to its sink: any run but a dry run."""
    may_stop_midway: bool
    """Whether it may stop after some of its writes: a preview sends its first work units
    (10 by default), then stops."""
    may_reorder_writes: bool
    """Whether writes may reach the server out of emission order."""
    recipe_waits: bool
    """Whether a real run of this recipe has a Commit wait (ADR-0009 §2). A dry run
    answers the same: it checks the recipe, it doesn't wait."""
    commit_wait_graph: DataHubGraph | None
    """The server this run's Commit wait reads; None when it doesn't wait."""
    frozen_versions_graph: DataHubGraph | None
    """The server on which a Release run checks and repairs its Frozen versions (ADR-0008);
    None when it may not: only one that the run writes to, in order and to the end."""


def read_delivery(ctx: PipelineContext, commit_wait_seconds: float) -> Delivery:
    """The delivery of the run of `ctx`. `commit_wait_seconds` 0 turns the Commit wait off."""
    sink = _read_sink(ctx.pipeline_config)
    writes = not ctx.dry_run_mode
    may_stop_midway = ctx.preview_mode and writes
    may_reorder_writes = sink is not None and sink.may_reorder_writes
    recipe_waits = ctx.graph is not None and commit_wait_seconds > 0 and may_reorder_writes
    to_server = sink is not None and sink.type == _REST
    may_repair = to_server and not may_reorder_writes and writes and not may_stop_midway
    return Delivery(
        sink_description="no pipeline config" if sink is None else str(sink),
        writes=writes,
        may_stop_midway=may_stop_midway,
        may_reorder_writes=may_reorder_writes,
        recipe_waits=recipe_waits,
        commit_wait_graph=ctx.graph if recipe_waits and writes else None,
        frozen_versions_graph=ctx.graph if may_repair else None,
    )


def _read_sink(pipeline_config: PipelineConfig | None) -> _Sink | None:
    """None without a pipeline config (the source built by hand, e.g. in tests). No sink
    block: the pipeline's default, datahub-rest, default mode."""
    if pipeline_config is None:
        return None
    if pipeline_config.sink is None:
        return _Sink(_REST, _DEFAULT_MODE)
    sink_type = pipeline_config.sink.type
    if sink_type != _REST:
        return _Sink(sink_type)
    config = pipeline_config.sink.config or {}
    return _Sink(_REST, str(config.get("mode", _DEFAULT_MODE)).upper())
