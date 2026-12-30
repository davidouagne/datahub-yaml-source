"""Whether the run writes, and what its sink guarantees about the order of its writes.

The source can't flush its sink, but it can read the recipe
(`ctx.pipeline_config`) and refuse, or warn about, what an out-of-order
delivery would break.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.source import SourceReport

from datahub_yaml_source.builders.dataset import declares_column_logical_parents
from datahub_yaml_source.models import HasStructuredProps
from datahub_yaml_source.urns import by_urn, structured_property_urn

if TYPE_CHECKING:
    from datahub.ingestion.api.common import PipelineContext
    from datahub.ingestion.run.pipeline_config import PipelineConfig

    from datahub_yaml_source.parsed_repository import ParsedRepository

REST = "datahub-rest"
ASYNC_DEFERRED_ASPECTS_TITLE = "Deferred aspects through an asynchronous sink"


def run_writes(ctx: PipelineContext) -> bool:
    """Whether this run sends anything to its sink: any run but a dry run.

    A preview does: it sends its first work units (10 by default), then stops.
    """
    return not ctx.dry_run_mode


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


def defined_and_assigned_properties(repository: ParsedRepository) -> list[str]:
    """The qualified names of the properties `repository` both defines and assigns,
    on any entity or column: the assignments a Commit wait waits for. Malformed names
    are left out: their documents fail when they are built."""
    defined = by_urn(
        structured_property_urn, (p.qualifiedName for p in repository.structured_properties)
    )
    assigned = by_urn(
        structured_property_urn,
        (
            name
            for doc in _documents_with_properties(repository)
            for name in doc.structuredProperties or {}
        ),
    )
    return sorted(defined[urn] for urn in assigned.keys() & defined.keys())


def _documents_with_properties(repository: ParsedRepository) -> Iterator[HasStructuredProps]:
    for doc in repository.all_documents():
        if isinstance(doc, HasStructuredProps):
            yield doc
    for dataset in repository.datasets:
        if dataset.schema_block is not None:
            yield from dataset.schema_block.fields


def check_deferred_aspects_sink(
    sink: Sink | None,
    repository: ParsedRepository,
    report: SourceReport,
    *,
    would_wait: bool,
    strict: bool = False,
) -> None:
    """Warn when Deferred aspects go through a sink that may reorder writes with
    no Commit wait before them.

    GMS validates a column logicalParent against the persisted schemas of both
    datasets, and a structured property assignment against the persisted
    definition of its property. An asynchronous sink can deliver them before
    what they depend on: GMS then rejects them with 422, and the whole batch
    carrying them. A Commit wait (`would_wait`: a real run of this recipe
    waits) avoids it, for the schemas and definitions the run itself writes.
    With `strict`, raise `ConfigurationError` instead, before anything is emitted.
    """
    if sink is None or not sink.may_reorder_writes or would_wait:
        return
    datasets = sorted(d.name for d in repository.datasets if declares_column_logical_parents(d))
    properties = defined_and_assigned_properties(repository)
    if not datasets and not properties:
        return
    context = sink.describe()
    if datasets:
        context += f"; datasets with column links: {', '.join(datasets)}"
    if properties:
        context += f"; properties defined and assigned: {', '.join(properties)}"
    if strict:
        raise ConfigurationError(
            f"{ASYNC_DEFERRED_ASPECTS_TITLE}: declare a 'datahub-rest' sink with "
            f"'mode: SYNC' ({context})."
        )
    report.warning(
        title=ASYNC_DEFERRED_ASPECTS_TITLE,
        message="DataHub validates a column logicalParent against the schemas already "
        "written on both datasets, and a structured property assignment against the "
        "property's definition already written. An asynchronous sink can send them "
        "before what they depend on: the server then rejects them with 422, and every "
        "other aspect of the same batch with them. This run doesn't wait for them "
        "first (no DataHub graph, or 'commit_wait_seconds: 0'): declare a "
        "'datahub-rest' sink with 'mode: SYNC'.",
        context=context,
    )
