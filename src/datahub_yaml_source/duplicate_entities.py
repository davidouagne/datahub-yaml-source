"""Entities that several documents declare.

Every document is emitted, so the last one replaces the aspects it shares with the
earlier ones: part of the YAML is lost, which is a Document problem.
"""

from collections.abc import Callable
from typing import Any, NamedTuple

from datahub.metadata.urns import AssertionUrn, ChartUrn, DashboardUrn
from datahub.utilities.urns.error import InvalidUrnError

from datahub_yaml_source import urns
from datahub_yaml_source.loader import ParsedRepository
from datahub_yaml_source.models import (
    AgentSkillDoc,
    AIAgentDoc,
    ApiDoc,
    ApplicationDoc,
    AssertionDoc,
    ChartDoc,
    ContainerDoc,
    DashboardDoc,
    DataFlowDoc,
    DataFlowJobRef,
    DataJobDoc,
    DataPlatformDoc,
    DataProcessInstanceDoc,
    DataProductDoc,
    DatasetDoc,
    DocumentDoc,
    DomainDoc,
    GlossaryNodeDoc,
    GlossaryTermDoc,
    IncidentDoc,
    MetricDoc,
    MLFeatureDoc,
    MLFeatureTableDoc,
    MLModelDoc,
    MLModelGroupDoc,
    MLPrimaryKeyDoc,
    QueryDoc,
    RawAspectDoc,
    RepositoryDoc,
    SemanticModelDoc,
    ServiceDoc,
    StructuredPropertyDoc,
    TagDoc,
)
from datahub_yaml_source.yaml_source_report import YamlSourceReport


class _Entity(NamedTuple):
    """What a document of one kind declares."""

    name_of: Callable[[Any], str]  # as messages name it
    urn_of: Callable[[Any], str]  # the URN its builder emits


def _with_instance(doc: ChartDoc | DashboardDoc) -> str:
    """The name in the URN of a chart or dashboard: the SDK prepends the instance."""
    return f"{doc.instance}.{doc.name}" if doc.instance else doc.name


def _data_job_urn(doc: DataJobDoc) -> str:
    return urns.data_job_urn(DataFlowJobRef(**doc.dataFlow.model_dump(), jobId=doc.jobId))


_ENTITIES: dict[type, _Entity] = {
    DataPlatformDoc: _Entity(lambda d: d.name, lambda d: urns.data_platform_urn(d.name)),
    TagDoc: _Entity(lambda d: d.name, lambda d: urns.tag_urn(d.name)),
    GlossaryNodeDoc: _Entity(lambda d: d.id, lambda d: urns.glossary_node_urn(d.id)),
    GlossaryTermDoc: _Entity(lambda d: d.id, lambda d: urns.glossary_term_urn(d.id)),
    StructuredPropertyDoc: _Entity(
        lambda d: d.qualifiedName,
        lambda d: urns.structured_property_urn(d.qualifiedName),
    ),
    DomainDoc: _Entity(lambda d: d.id, lambda d: urns.domain_urn(d.id)),
    ApplicationDoc: _Entity(lambda d: d.id, lambda d: urns.application_urn(d.id)),
    ContainerDoc: _Entity(lambda d: d.name, urns.container_urn),
    DatasetDoc: _Entity(lambda d: d.name, urns.dataset_urn),
    ChartDoc: _Entity(lambda d: d.name, lambda d: ChartUrn(d.platform, _with_instance(d)).urn()),
    DashboardDoc: _Entity(
        lambda d: d.name, lambda d: DashboardUrn(d.platform, _with_instance(d)).urn()
    ),
    QueryDoc: _Entity(lambda d: d.id, lambda d: urns.query_urn(d.id)),
    IncidentDoc: _Entity(lambda d: d.id, lambda d: urns.incident_urn(d.id)),
    DocumentDoc: _Entity(lambda d: d.id, lambda d: urns.document_urn(d.id)),
    MLFeatureTableDoc: _Entity(lambda d: d.name, urns.ml_feature_table_urn),
    MLFeatureDoc: _Entity(lambda d: f"{d.featureNamespace}.{d.name}", urns.ml_feature_urn),
    MLPrimaryKeyDoc: _Entity(lambda d: f"{d.featureNamespace}.{d.name}", urns.ml_primary_key_urn),
    MLModelGroupDoc: _Entity(lambda d: d.name, urns.ml_model_group_urn),
    MLModelDoc: _Entity(lambda d: d.name, urns.ml_model_urn),
    SemanticModelDoc: _Entity(lambda d: d.id, urns.semantic_model_urn),
    MetricDoc: _Entity(lambda d: d.id, urns.metric_urn),
    RepositoryDoc: _Entity(lambda d: d.id, lambda d: urns.repository_urn(d.id)),
    ApiDoc: _Entity(lambda d: d.id, lambda d: urns.api_urn(d.id)),
    AgentSkillDoc: _Entity(lambda d: d.id, lambda d: urns.agent_skill_urn(d.id)),
    AIAgentDoc: _Entity(lambda d: d.id, lambda d: urns.ai_agent_urn(d.id)),
    ServiceDoc: _Entity(lambda d: d.id, lambda d: urns.service_urn(d.id)),
    DataProductDoc: _Entity(lambda d: d.id, lambda d: urns.data_product_urn(d.id)),
    DataFlowDoc: _Entity(lambda d: d.flowId, urns.data_flow_urn),
    DataJobDoc: _Entity(lambda d: d.jobId, _data_job_urn),
    DataProcessInstanceDoc: _Entity(lambda d: d.id, lambda d: urns.data_process_instance_urn(d.id)),
    AssertionDoc: _Entity(lambda d: d.id, lambda d: AssertionUrn(d.id).urn()),
}


def report_duplicate_entities(repository: ParsedRepository, report: YamlSourceReport) -> None:
    """Report each entity that several documents declare, once.

    Raw aspects are left out: several of them for one entity are normal.
    """
    declarations: dict[str, list[Any]] = {}
    for doc in repository.all_documents():
        if isinstance(doc, RawAspectDoc):
            continue
        entity = _ENTITIES[type(doc)]
        try:
            urn = entity.urn_of(doc)
        except (InvalidUrnError, ValueError):
            continue  # Malformed: reported when it is built.
        declarations.setdefault(urn, []).append(doc)

    for urn, docs in declarations.items():
        if len(docs) > 1:
            report.report_duplicate_entity(
                f"{_describe(docs[-1], urn)} is declared by {len(docs)} documents"
            )


def _describe(doc: Any, urn: str) -> str:  # noqa: ANN401 -- a document of any kind
    # A container's URN is a hash: its key says more.
    identity = (
        f"platform={doc.platform}, database={doc.database}, schema={doc.schema_name}"
        if isinstance(doc, ContainerDoc)
        else urn
    )
    return f"{doc.kind} '{_ENTITIES[type(doc)].name_of(doc)}' ({identity})"
