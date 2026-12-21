"""Deferred aspects emitted last, after what they depend on is readable (ADR-0009).

GMS validates a column logicalParent against the persisted schemas of both
datasets, and a structured property assignment against the property's
persisted definition. Every work unit carrying one of these Deferred aspects
is set aside and emitted after all others, so none depends on file order or
can take another entity's aspects down with its batch.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    LogicalParentClass,
    SchemaMetadataClass,
    StructuredPropertiesClass,
    StructuredPropertyDefinitionClass,
)
from datahub.metadata.urns import SchemaFieldUrn, Urn

from datahub_yaml_source.sink import Sink
from datahub_yaml_source.yaml_source_report import YamlSourceReport

if TYPE_CHECKING:
    from datahub.ingestion.api.common import PipelineContext
    from datahub.ingestion.graph.client import DataHubGraph

LOGICAL_PARENT = LogicalParentClass.ASPECT_NAME
SCHEMA_METADATA = SchemaMetadataClass.ASPECT_NAME
STRUCTURED_PROPERTIES = StructuredPropertiesClass.ASPECT_NAME
PROPERTY_DEFINITION = StructuredPropertyDefinitionClass.ASPECT_NAME
# Seconds between two rounds of reads: fixed, not configurable (ADR-0009).
ROUND_INTERVAL = 2.0


def would_wait(graph: DataHubGraph | None, wait_seconds: float, sink: Sink | None) -> bool:
    """Whether a real run of this recipe has a Commit wait (ADR-0009 §2).

    It does when its sink may deliver writes out of order and a graph can read
    the server back; `wait_seconds` 0 turns the wait off. A dry run of the same
    recipe answers the same: it checks the recipe, it doesn't wait.
    """
    return graph is not None and wait_seconds > 0 and sink is not None and sink.may_reorder_writes


def commit_wait_for(
    ctx: PipelineContext, wait_seconds: float, sink: Sink | None, report: YamlSourceReport
) -> CommitWait | None:
    """The run's Commit wait; None when it doesn't wait, a dry run or a preview included."""
    if ctx.graph is None or ctx.dry_run_mode or ctx.preview_mode:
        return None
    if not would_wait(ctx.graph, wait_seconds, sink):
        return None
    return CommitWait(ctx.graph, wait_seconds, report)


def _aspect_name(wu: MetadataWorkUnit) -> str | None:
    return getattr(wu.metadata, "aspectName", None)


def deferred_aspects_last(
    stream: Iterable[MetadataWorkUnit], commit_wait: CommitWait | None = None
) -> Iterator[MetadataWorkUnit]:
    """Yield `stream` with every Deferred aspect work unit moved to the end.

    Dataset links first, then column links, then structured property
    assignments, each group in stream order. With `commit_wait`, wait before
    them until the server shows the columns the column links join (for the
    schemas this stream emits) and the definitions of the assigned properties
    (for those this stream defines).
    """
    dataset_links: list[MetadataWorkUnit] = []
    column_links: list[tuple[MetadataWorkUnit, ColumnLink]] = []
    assignments: list[MetadataWorkUnit] = []
    emitted: set[str] = set()
    defined: set[str] = set()
    for wu in stream:
        aspect_name = _aspect_name(wu)
        if aspect_name == STRUCTURED_PROPERTIES:
            assignments.append(wu)
            continue
        if aspect_name == PROPERTY_DEFINITION:
            defined.add(wu.get_urn())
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
    if commit_wait is not None:
        commit_wait.wait(
            [link for _, link in column_links],
            emitted,
            _assigned_properties(assignments),
            defined,
        )
    yield from dataset_links
    yield from (wu for wu, _ in column_links)
    yield from assignments


def _assigned_properties(assignments: Iterable[MetadataWorkUnit]) -> list[str]:
    """The URNs of the properties `assignments` set, once each, in stream order."""
    urns: dict[str, None] = {}
    for wu in assignments:
        aspect = getattr(wu.metadata, "aspect", None)
        if isinstance(aspect, StructuredPropertiesClass):
            urns.update((p.propertyUrn, None) for p in aspect.properties)
    return list(urns)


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


class CommitWait:
    """Wait until the server shows what the Deferred aspects depend on (ADR-0009).

    Read only: one `schemaMetadata` read per dataset, or `propertyDefinition`
    read per property, not confirmed yet, every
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

    def wait(
        self,
        links: Iterable[ColumnLink],
        emitted: set[str],
        properties: Iterable[str] = (),
        defined: Collection[str] = (),
    ) -> None:
        """Wait for the field paths of every link whose two datasets this run emits,
        and for the definition of every assigned property this run defines."""
        columns: dict[str, _ColumnsVisible] = {}
        for link in links:
            if link.child_dataset in emitted and link.parent_dataset in emitted:
                for dataset, field_path in (
                    (link.child_dataset, link.child_field),
                    (link.parent_dataset, link.parent_field),
                ):
                    columns.setdefault(dataset, _ColumnsVisible(dataset)).fields.add(field_path)
        pending: dict[str, _Pending] = {
            **columns,
            **{urn: _DefinitionReadable(urn) for urn in properties if urn in defined},
        }
        if not pending:
            return
        start = self._clock()
        try:
            while True:
                for urn in list(pending):
                    if pending[urn].committed(self._graph):
                        del pending[urn]
                        self._report.commit_wait_confirmed += 1
                if not pending:
                    return
                if self._clock() - start + ROUND_INTERVAL > self._timeout:
                    self._timed_out(sorted(pending))
                    return
                self._sleep(ROUND_INTERVAL)
        except Exception as e:
            self._report.warning(
                title="Commit wait failed",
                message="Reading the server back failed, so the wait stopped. The "
                "Deferred aspects (logicalParent, structuredProperties) are emitted "
                "anyway; the server may reject column links whose schemas, and "
                "assignments whose property definitions, it doesn't show yet.",
                context=str(sorted(pending)),
                exc=e,
            )
        finally:
            self._report.commit_wait_seconds = self._clock() - start

    def _timed_out(self, not_visible: list[str]) -> None:
        for urn in not_visible:
            self._report.commit_wait_not_visible.append(urn)
        self._report.warning(
            title="Commit wait timed out",
            message=f"After {self._timeout:g} s, the server still doesn't show every "
            "column the logicalParent join, or every structured property definition "
            "the assignments use. They are emitted anyway; the server may reject the "
            "links of these datasets and the assignments of these properties. Raise "
            "'commit_wait_seconds', or use a 'datahub-rest' sink in 'mode: SYNC'.",
            context=", ".join(not_visible),
        )


@dataclass
class _ColumnsVisible:
    """A dataset whose persisted schema must show these field paths."""

    urn: str
    fields: set[str] = field(default_factory=set)

    def committed(self, graph: DataHubGraph) -> bool:
        # Fields, not the aspect's presence: an update's old schema lacks the new column.
        schema = graph.get_aspect(self.urn, SchemaMetadataClass)
        return schema is not None and self.fields <= {f.fieldPath for f in schema.fields}


@dataclass(frozen=True)
class _DefinitionReadable:
    """A structured property whose persisted definition must be readable."""

    urn: str

    def committed(self, graph: DataHubGraph) -> bool:
        return graph.get_aspect(self.urn, StructuredPropertyDefinitionClass) is not None


_Pending = _ColumnsVisible | _DefinitionReadable
