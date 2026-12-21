"""What the run's sink guarantees about the order its writes reach the server.

The source can't flush its sink, but it can read the recipe
(`ctx.pipeline_config`) and refuse, or warn about, what an out-of-order
delivery would break.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datahub.ingestion.run.pipeline_config import PipelineConfig

REST = "datahub-rest"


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
