"""logicalParent emitted last, after the schemas they join are readable (ADR-0009).

GMS validates a column logicalParent against the persisted schemas of both
datasets. Every logicalParent work unit of the run is set aside and emitted
after all others, so no link depends on file order.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import LogicalParentClass, SchemaMetadataClass
from datahub.metadata.urns import SchemaFieldUrn, Urn

from datahub_yaml_source.sink import Sink
from datahub_yaml_source.yaml_source_report import YamlSourceReport

if TYPE_CHECKING:
    from datahub.ingestion.api.common import PipelineContext
    from datahub.ingestion.graph.client import DataHubGraph

LOGICAL_PARENT = LogicalParentClass.ASPECT_NAME
SCHEMA_METADATA = SchemaMetadataClass.ASPECT_NAME
# Seconds between two rounds of reads: fixed, not configurable (ADR-0009).
ROUND_INTERVAL = 2.0


def would_wait(graph: DataHubGraph | None, wait_seconds: float, sink: Sink | None) -> bool:
    """Whether a real run of this recipe waits for its schemas (ADR-0009 §2).

    It does when its sink may deliver writes out of order and a graph can read
    the server back; `wait_seconds` 0 turns the wait off. A dry run of the same
    recipe answers the same: it checks the recipe, it doesn't wait.
    """
    return graph is not None and wait_seconds > 0 and sink is not None and sink.may_reorder_writes


def schema_wait_for(
    ctx: PipelineContext, wait_seconds: float, sink: Sink | None, report: YamlSourceReport
) -> SchemaWait | None:
    """The run's Schema wait; None when it doesn't wait, a dry run or a preview included."""
    if ctx.graph is None or ctx.dry_run_mode or ctx.preview_mode:
        return None
    if not would_wait(ctx.graph, wait_seconds, sink):
        return None
    return SchemaWait(ctx.graph, wait_seconds, report)


def _aspect_name(wu: MetadataWorkUnit) -> str | None:
    return getattr(wu.metadata, "aspectName", None)


def logical_parents_last(
    stream: Iterable[MetadataWorkUnit], schema_wait: SchemaWait | None = None
) -> Iterator[MetadataWorkUnit]:
    """Yield `stream` with every logicalParent work unit moved to the end.

    Dataset links first, then column links, each in stream order. With
    `schema_wait`, wait before them until the server shows the columns the
    column links join, for the schemas this stream emits.
    """
    dataset_links: list[MetadataWorkUnit] = []
    column_links: list[tuple[MetadataWorkUnit, ColumnLink]] = []
    emitted: set[str] = set()
    for wu in stream:
        aspect_name = _aspect_name(wu)
        if aspect_name == LOGICAL_PARENT:
            link = _column_link(wu)
            if link is None:
                dataset_links.append(wu)
            else:
                column_links.append((wu, link))
            continue
        if aspect_name == SCHEMA_METADATA:
            emitted.add(wu.get_urn())
        yield wu
    if schema_wait is not None:
        schema_wait.wait([link for _, link in column_links], emitted)
    yield from dataset_links
    yield from (wu for wu, _ in column_links)


def _column_link(wu: MetadataWorkUnit) -> ColumnLink | None:
    """The column link a logicalParent work unit carries; None for a dataset link."""
    aspect = getattr(wu.metadata, "aspect", None)
    if not isinstance(aspect, LogicalParentClass) or aspect.parent is None:
        return None
    child = Urn.from_string(wu.get_urn())
    if not isinstance(child, SchemaFieldUrn):
        return None
    parent = SchemaFieldUrn.from_string(aspect.parent.destinationUrn)
    return ColumnLink(child.parent, child.field_path, parent.parent, parent.field_path)


@dataclass(frozen=True)
class ColumnLink:
    """A column-level logicalParent: the child column realises the parent column."""

    child_dataset: str
    child_field: str
    parent_dataset: str
    parent_field: str


class SchemaWait:
    """Wait until the server shows the schemas that column links join (ADR-0009).

    Read only: one `schemaMetadata` read per dataset not confirmed yet, every
    `ROUND_INTERVAL` seconds, until all are confirmed or `timeout_seconds` runs out.
    Never raises: a timeout or a failed read is one warning, and the caller
    emits the links anyway.
    """

    def __init__(
        self,
        graph: DataHubGraph,
        timeout_seconds: float,
        report: YamlSourceReport,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._graph = graph
        self._timeout = timeout_seconds
        self._report = report
        self._clock = clock
        self._sleep = sleep

    def wait(self, links: Iterable[ColumnLink], emitted: set[str]) -> None:
        """Wait for the field paths of every link whose two datasets this run emits."""
        pending: dict[str, set[str]] = {}
        for link in links:
            if link.child_dataset in emitted and link.parent_dataset in emitted:
                pending.setdefault(link.child_dataset, set()).add(link.child_field)
                pending.setdefault(link.parent_dataset, set()).add(link.parent_field)
        if not pending:
            return
        start = self._clock()
        try:
            while True:
                for urn in list(pending):
                    if pending[urn] <= self._visible_fields(urn):
                        del pending[urn]
                        self._report.schema_wait_confirmed_datasets += 1
                if not pending:
                    return
                if self._clock() - start + ROUND_INTERVAL > self._timeout:
                    self._timed_out(sorted(pending))
                    return
                self._sleep(ROUND_INTERVAL)
        except Exception as e:
            self._report.warning(
                title="Schema wait failed",
                message="Reading the schemas from the server failed, so the wait "
                "stopped. The logicalParent are emitted anyway; the server may reject "
                "column links whose schemas it doesn't show yet.",
                context=str(sorted(pending)),
                exc=e,
            )
        finally:
            self._report.schema_wait_seconds = self._clock() - start

    def _timed_out(self, not_visible: list[str]) -> None:
        for urn in not_visible:
            self._report.schema_wait_not_visible.append(urn)
        self._report.warning(
            title="Schema wait timed out",
            message=f"After {self._timeout:g} s, the server still doesn't show every "
            "column that the logicalParent join. They are emitted anyway; the server "
            "may reject the links of these datasets. Raise "
            "'logical_parent_wait_seconds', or use a 'datahub-rest' sink in "
            "'mode: SYNC'.",
            context=", ".join(not_visible),
        )

    def _visible_fields(self, dataset_urn: str) -> set[str]:
        schema = self._graph.get_aspect(dataset_urn, SchemaMetadataClass)
        return {f.fieldPath for f in schema.fields} if schema is not None else set()
