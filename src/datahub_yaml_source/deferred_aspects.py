"""Warns about Deferred aspects that may reach the server before what they depend on.

The source can't flush its sink, but it knows from the documents which Deferred aspects
the run will emit, and from its `Delivery` whether an out-of-order delivery would break them.
"""

from __future__ import annotations

from collections.abc import Iterator

from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.source import SourceReport

from datahub_yaml_source.builders.dataset import declares_column_logical_parents
from datahub_yaml_source.delivery import Delivery
from datahub_yaml_source.models import HasStructuredProps
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.urns import by_urn, structured_property_urn

ASYNC_DEFERRED_ASPECTS_TITLE = "Deferred aspects through an asynchronous sink"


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


def check_deferred_aspects(
    delivery: Delivery, repository: ParsedRepository, report: SourceReport, *, strict: bool = False
) -> None:
    """Warn when Deferred aspects go through a sink that may reorder writes with
    no Commit wait before them.

    GMS validates a column logicalParent against the persisted schemas of both
    datasets, and a structured property assignment against the persisted
    definition of its property. An asynchronous sink can deliver them before
    what they depend on: GMS then rejects them with 422, and the whole batch
    carrying them. A Commit wait (`recipe_waits`: a real run of this recipe
    waits) avoids it, for the schemas and definitions the run itself writes.
    With `strict`, raise `ConfigurationError` instead, before anything is emitted. A dry
    run writes nothing: it shows the warning, never fails.
    """
    if not delivery.may_reorder_writes or delivery.recipe_waits:
        return
    datasets = sorted(d.name for d in repository.datasets if declares_column_logical_parents(d))
    properties = defined_and_assigned_properties(repository)
    if not datasets and not properties:
        return
    context = delivery.sink_description
    if datasets:
        context += f"; datasets with column links: {', '.join(datasets)}"
    if properties:
        context += f"; properties defined and assigned: {', '.join(properties)}"
    if strict and delivery.writes:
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
