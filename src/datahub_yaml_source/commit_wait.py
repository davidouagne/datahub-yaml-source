"""Deferred aspects emitted last, after what they depend on is readable (ADR-0009).

GMS validates a column logicalParent against the persisted schemas of both
datasets, and a structured property assignment against the property's
persisted definition. Every work unit carrying one of these Deferred aspects
is set aside and emitted after all others, so none depends on file order or
can take another entity's aspects down with its batch.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    LogicalParentClass,
    SchemaMetadataClass,
    StructuredPropertiesClass,
    StructuredPropertyDefinitionClass,
)
from datahub.metadata.urns import SchemaFieldUrn, Urn

from datahub_yaml_source.catalog import Catalog, Expectation
from datahub_yaml_source.yaml_source_report import YamlSourceReport

LOGICAL_PARENT = LogicalParentClass.ASPECT_NAME
SCHEMA_METADATA = SchemaMetadataClass.ASPECT_NAME
STRUCTURED_PROPERTIES = StructuredPropertiesClass.ASPECT_NAME
PROPERTY_DEFINITION = StructuredPropertyDefinitionClass.ASPECT_NAME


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
    read per property, not confirmed yet, in each round of reads, until all are
    confirmed or `timeout_seconds` runs out.
    Never raises: a timeout or a failed read is one warning, and the caller
    emits the Deferred aspects anyway.
    """

    def __init__(self, catalog: Catalog, timeout_seconds: float, report: YamlSourceReport) -> None:
        self._catalog = catalog
        self._timeout = timeout_seconds
        self._report = report

    def wait(
        self,
        links: Iterable[ColumnLink],
        emitted: set[str],
        properties: Iterable[str] = (),
        defined: Collection[str] = (),
    ) -> None:
        """Wait for the field paths of every link whose two datasets this run emits,
        and for the definition of every assigned property this run defines."""
        columns: dict[str, set[str]] = {}
        for link in links:
            if link.child_dataset in emitted and link.parent_dataset in emitted:
                columns.setdefault(link.child_dataset, set()).add(link.child_field)
                columns.setdefault(link.parent_dataset, set()).add(link.parent_field)
        expected: list[Expectation[Any]] = [
            *(_columns_visible(dataset, fields) for dataset, fields in columns.items()),
            *(_definition_readable(urn) for urn in dict.fromkeys(properties) if urn in defined),
        ]
        if not expected:
            return
        outcome = self._catalog.read_until_confirmed(expected, self._timeout, self._confirmed)
        self._report.commit_wait_seconds = outcome.seconds
        not_confirmed = sorted(e.urn for e in outcome.unconfirmed)
        if outcome.error is not None:
            self._report.warning(
                title="Commit wait failed",
                message="Reading the server back failed, so the wait stopped. The "
                "Deferred aspects (logicalParent, structuredProperties) are emitted "
                "anyway; the server may reject column links whose schemas, and "
                "assignments whose property definitions, it doesn't show yet.",
                context=str(not_confirmed),
                exc=outcome.error,
            )
        elif not_confirmed:
            self._timed_out(not_confirmed)

    def _confirmed(self) -> None:
        self._report.commit_wait_confirmed += 1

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


def _columns_visible(dataset: str, fields: set[str]) -> Expectation[SchemaMetadataClass]:
    """The dataset's persisted schema must show these field paths."""

    # Fields, not the aspect's presence: an update's old schema lacks the new column.
    def differences(schema: SchemaMetadataClass | None) -> list[str]:
        if schema is None:
            return ["aspect missing"]
        return sorted(fields - {f.fieldPath for f in schema.fields})

    return Expectation(dataset, SchemaMetadataClass, differences)


def _definition_readable(urn: str) -> Expectation[StructuredPropertyDefinitionClass]:
    """The structured property's persisted definition must be readable."""
    return Expectation(
        urn,
        StructuredPropertyDefinitionClass,
        lambda definition: [] if definition is not None else ["aspect missing"],
    )
