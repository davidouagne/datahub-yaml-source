"""Compiles parsed documents into DataHub work units (ADR-0010 §4).

Everything between loading and delivery: which documents declare the same entity, what
their references stand for, the order of the kinds, and the builders. It uses no pipeline,
no server and no clock, so that whatever holds the same documents can compile them again. What a run
adds is up to `YamlSource`: the strict rule, frozen versions, and the work unit processors.
"""

from collections.abc import Iterator, Sequence
from typing import Any

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.sdk._attribution import KnownAttribution, change_default_attribution
from pydantic import BaseModel

from datahub_yaml_source.dataset_references import DatasetReferenceCheck
from datahub_yaml_source.duplicate_entities import report_duplicate_entities
from datahub_yaml_source.duplicate_events import DuplicateEventCheck
from datahub_yaml_source.emitted_aspects import check_emitted_aspects
from datahub_yaml_source.emitted_urns import check_emitted_urns
from datahub_yaml_source.kinds import KINDS, Kind
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.urns import ReferenceIndex
from datahub_yaml_source.yaml_source_report import YamlSourceReport


def compile_documents(
    repository: ParsedRepository,
    external_datasets: Sequence[str] | None,
    report: YamlSourceReport,
) -> Iterator[MetadataWorkUnit]:
    """Yield the work units of every document, parents before children.

    Lazy: a document is built once the work units before its own are consumed, and `report`
    is complete only at the end. Every Document problem goes to `report`; none is raised.
    """
    report_duplicate_entities(repository, report)
    index = ReferenceIndex(repository, external_datasets)
    dataset_references = DatasetReferenceCheck(index, report)
    duplicate_events = DuplicateEventCheck(report)
    for kind in KINDS:
        documents = getattr(repository, kind.documents)
        for doc in documents if kind.sort is None else kind.sort(documents):
            report.count_scanned(kind.counter)
            workunits = _build(kind, doc, index, dataset_references, report)
            duplicate_events.record(workunits)
            yield from workunits
    dataset_references.report_summary()
    duplicate_events.report_duplicates()


def _build(
    kind: Kind[Any],
    doc: BaseModel,
    index: ReferenceIndex,
    dataset_references: DatasetReferenceCheck,
    report: YamlSourceReport,
) -> list[MetadataWorkUnit]:
    """Run a builder, converting any failure into a reported warning instead
    of aborting the whole ingestion (one bad document shouldn't take down
    everything else). The document's work units are released only once its
    builder has finished and their URNs and aspects are checked, so a document that fails
    emits nothing."""
    described = f"{kind.name} '{kind.name_of(doc)}'"
    try:
        dataset_references.check(doc, described)
        # As a pipeline does, from the same private module: otherwise the SDK takes the
        # metadata for a user's edit, and puts a description in `editableDatasetProperties`.
        with change_default_attribution(KnownAttribution.INGESTION):
            workunits = list(kind.build(doc, index, report))
        check_emitted_urns(workunits)
        check_emitted_aspects(workunits)
    except Exception as e:
        report.report_failed_build(f"{described}: {e}", e)
        return []
    return workunits
