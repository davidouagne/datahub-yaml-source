from collections import defaultdict, deque
from collections.abc import Iterable

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import DisplayPropertiesClass, DomainPropertiesClass

from datahub_yaml_source.builders.common import common_aspect_mcps, mcp_workunit
from datahub_yaml_source.models import DomainDoc
from datahub_yaml_source.references import References
from datahub_yaml_source.urns import ReferenceIndex, domain_urn
from datahub_yaml_source.yaml_source_report import YamlSourceReport


def topological_sort_domains(domains: list[DomainDoc]) -> list[DomainDoc]:
    """Order domains so every parent precedes its children. Kahn's algorithm,
    mirroring `builders.container.topological_sort_containers()`. A domain
    whose `parentDomain` isn't itself declared is treated as a root; any
    cycle is broken by appending the remaining nodes in original order.
    Domains are identified by URN: `parentDomain` may be written as one."""
    by_urn: dict[str, DomainDoc] = {domain_urn(d.id): d for d in domains}
    children: dict[str, list[str]] = defaultdict(list)
    indegree: dict[str, int] = dict.fromkeys(by_urn, 0)

    for urn, doc in by_urn.items():
        parent_urn = domain_urn(doc.parentDomain) if doc.parentDomain else None
        if parent_urn in by_urn:
            children[parent_urn].append(urn)
            indegree[urn] += 1

    queue: deque[str] = deque(k for k, d in indegree.items() if d == 0)
    order: list[DomainDoc] = []
    seen = set()

    while queue:
        key = queue.popleft()
        if key in seen:
            continue
        seen.add(key)
        order.append(by_urn[key])
        for child_key in children[key]:
            indegree[child_key] -= 1
            if indegree[child_key] == 0:
                queue.append(child_key)

    leftover = [doc for key, doc in by_urn.items() if key not in seen]
    order.extend(leftover)
    return order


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
