from collections.abc import Iterable

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import DisplayPropertiesClass, DomainPropertiesClass

from datahub_yaml_source.builders.common import common_aspect_mcps, mcp_workunit
from datahub_yaml_source.builders.ordering import parents_first
from datahub_yaml_source.models import DomainDoc
from datahub_yaml_source.references import References
from datahub_yaml_source.urns import ReferenceIndex, domain_urn
from datahub_yaml_source.yaml_source_report import YamlSourceReport


def domains_parents_first(domains: list[DomainDoc]) -> list[DomainDoc]:
    # By URN: `id` and `parentDomain` may each be written as a name or as a URN.
    return parents_first(
        domains,
        lambda doc: domain_urn(doc.id),
        lambda doc: domain_urn(doc.parentDomain) if doc.parentDomain else None,
    )


def build_domain(
    doc: DomainDoc, index: ReferenceIndex, report: YamlSourceReport
) -> Iterable[MetadataWorkUnit]:
    context = f"DOMAIN '{doc.id}'"
    entity_urn = domain_urn(doc.id)

    parent_domain_urn = None
    if doc.parentDomain:
        refs = References(index, report, context)
        parent_domain_urn = refs.domain(doc.parentDomain, field="parentDomain")

    yield mcp_workunit(
        entity_urn,
        DomainPropertiesClass(
            name=doc.name, description=doc.description, parentDomain=parent_domain_urn
        ),
    )

    if doc.displayProperties:
        yield mcp_workunit(
            entity_urn, DisplayPropertiesClass(colorHex=doc.displayProperties.colorHex)
        )

    yield from common_aspect_mcps(entity_urn, doc, index, report, context)
