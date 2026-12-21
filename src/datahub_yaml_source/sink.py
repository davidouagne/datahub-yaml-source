"""What the run's sink guarantees about the order its writes reach the server.

The source can't flush its sink, but it can read the recipe
(`ctx.pipeline_config`) and refuse, or warn about, what an out-of-order
delivery would break.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.source import SourceReport

from datahub_yaml_source.builders.dataset import declares_column_logical_parents

if TYPE_CHECKING:
    from datahub.ingestion.run.pipeline_config import PipelineConfig

    from datahub_yaml_source.loader import ParsedRepository

REST = "datahub-rest"
ASYNC_LOGICAL_PARENT_TITLE = "Column logicalParent through an asynchronous sink"


@dataclass(frozen=True)
class Sink:
    """The run's sink as its recipe declares it.

    `mode` is the `datahub-rest` mode, upper-cased (`ASYNC_BATCH` when the
    recipe names none); None for any other sink.
    """

    type: str
    mode: str | None = None

    @property
    def may_reorder_writes(self) -> bool:
        """Whether writes may reach the server out of emission order.

        `datahub-rest` batches by URN by default (`ASYNC_BATCH`), with no order
        across URNs; any mode but `SYNC`, unknown ones included, gives no order
        guarantee. `datahub-kafka` partitions by URN. File and console sinks keep
        the emission order.
        """
        return self.type == "datahub-kafka" or (self.type == REST and self.mode != "SYNC")

    def describe(self) -> str:
        return f"sink: {self.type}" + (f", mode: {self.mode}" if self.mode is not None else "")


def read_sink(pipeline_config: PipelineConfig | None) -> Sink | None:
    """The run's sink; None without pipeline config (the source built by hand, e.g.
    in tests). No sink block: the pipeline's default, datahub-rest, default mode."""
    if pipeline_config is None:
        return None
    if pipeline_config.sink is None:
        return Sink(REST, "ASYNC_BATCH")
    sink_type = pipeline_config.sink.type
    if sink_type != REST:
        return Sink(sink_type)
    config = pipeline_config.sink.config or {}
    return Sink(REST, str(config.get("mode", "ASYNC_BATCH")).upper())


def check_logical_parent_sink(
    sink: Sink | None,
    repository: ParsedRepository,
    report: SourceReport,
    *,
    would_wait: bool,
    strict: bool = False,
) -> None:
    """Warn when column-level logicalParent go through a sink that may reorder writes
    with no Schema wait before them.

    GMS validates a column logicalParent against the persisted schemas of both
    datasets. An asynchronous sink can deliver the link before those schemas are
    written: GMS then rejects it with 422, and the whole batch carrying it. A
    Schema wait (`would_wait`: a real run of this recipe waits) avoids it.
    With `strict`, raise `ConfigurationError` instead, before anything is emitted.
    """
    if sink is None or not sink.may_reorder_writes or would_wait:
        return
    datasets = sorted(d.name for d in repository.datasets if declares_column_logical_parents(d))
    if not datasets:
        return
    context = f"{sink.describe()}; datasets: {', '.join(datasets)}"
    if strict:
        raise ConfigurationError(
            f"{ASYNC_LOGICAL_PARENT_TITLE}: declare a 'datahub-rest' sink with "
            f"'mode: SYNC' ({context})."
        )
    report.warning(
        title=ASYNC_LOGICAL_PARENT_TITLE,
        message="DataHub validates a column logicalParent against the schemas already "
        "written on both datasets. An asynchronous sink can send the link before them: "
        "the server then rejects it with 422, and every other aspect of the same batch "
        "with it. This run doesn't wait for the schemas first (no DataHub graph, or "
        "'logical_parent_wait_seconds: 0'): declare a 'datahub-rest' sink with "
        "'mode: SYNC'.",
        context=context,
    )
