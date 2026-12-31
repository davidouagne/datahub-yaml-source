"""Entities that several documents declare.

Every document is emitted, so the last one replaces the aspects it shares with the
earlier ones: part of the YAML is lost, which is a Document problem.
"""

from collections.abc import Callable, Iterable
from typing import Any

from datahub.metadata.urns import AssertionUrn
from datahub.utilities.urns.error import InvalidUrnError

from datahub_yaml_source import urns
from datahub_yaml_source.kinds import KIND_BY_MODEL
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
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.yaml_source_report import YamlSourceReport


def _data_job_urn(doc: DataJobDoc) -> str:
    return urns.data_job_urn(DataFlowJobRef(**doc.dataFlow.model_dump(), jobId=doc.jobId))


# The URN that the builder of each kind emits.
_URN_OF: dict[type, Callable[[Any], str]] = {
    DataPlatformDoc: lambda d: urns.data_platform_urn(d.name),
    TagDoc: lambda d: urns.tag_urn(d.name),
    GlossaryNodeDoc: lambda d: urns.glossary_node_urn(d.id),
    GlossaryTermDoc: lambda d: urns.glossary_term_urn(d.id),
    StructuredPropertyDoc: lambda d: urns.structured_property_urn(d.qualifiedName),
    DomainDoc: lambda d: urns.domain_urn(d.id),
    ApplicationDoc: lambda d: urns.application_urn(d.id),
    ContainerDoc: urns.container_urn,
    DatasetDoc: urns.dataset_urn,
    ChartDoc: urns.chart_urn,
    DashboardDoc: urns.dashboard_urn,
    QueryDoc: lambda d: urns.query_urn(d.id),
    IncidentDoc: lambda d: urns.incident_urn(d.id),
    DocumentDoc: lambda d: urns.document_urn(d.id),
    MLFeatureTableDoc: urns.ml_feature_table_urn,
    MLFeatureDoc: urns.ml_feature_urn,
    MLPrimaryKeyDoc: urns.ml_primary_key_urn,
    MLModelGroupDoc: urns.ml_model_group_urn,
    MLModelDoc: urns.ml_model_urn,
    SemanticModelDoc: urns.semantic_model_urn,
    MetricDoc: urns.metric_urn,
    RepositoryDoc: lambda d: urns.repository_urn(d.id),
    ApiDoc: lambda d: urns.api_urn(d.id),
    AgentSkillDoc: lambda d: urns.agent_skill_urn(d.id),
    AIAgentDoc: lambda d: urns.ai_agent_urn(d.id),
    ServiceDoc: lambda d: urns.service_urn(d.id),
    DataProductDoc: lambda d: urns.data_product_urn(d.id),
    DataFlowDoc: urns.data_flow_urn,
    DataJobDoc: _data_job_urn,
    DataProcessInstanceDoc: lambda d: urns.data_process_instance_urn(d.id),
    AssertionDoc: lambda d: AssertionUrn(d.id).urn(),
}


def report_duplicate_entities(repository: ParsedRepository, report: YamlSourceReport) -> None:
    """Report each entity that several documents declare, once.

    Raw aspects are left out: several of them for one entity are normal.
    """
    declarations: dict[str, list[Any]] = {}
    # A logical dataset has no document of its own: its SEMANTIC_MODEL declares it.
    models_of: dict[str, set[str]] = {}
    for doc in repository.all_documents():
        if isinstance(doc, RawAspectDoc):
            continue
        urn_of = _URN_OF[type(doc)]
        try:
            urn = urn_of(doc)
            members = _logical_dataset_urns(doc) if isinstance(doc, SemanticModelDoc) else ()
        except (InvalidUrnError, ValueError):
            continue  # Malformed: reported when it is built.
        declarations.setdefault(urn, []).append(doc)
        for member in members:
            declarations.setdefault(member, []).append(doc)
            models_of.setdefault(member, set()).add(urn)

    for urn, docs in declarations.items():
        if len(docs) <= 1:
            continue
        if urn not in models_of:
            described = _describe(docs[-1], urn)
        elif len(models_of[urn]) == 1 and all(isinstance(d, SemanticModelDoc) for d in docs):
            continue  # One model declared twice: reported as such.
        else:
            model = [d for d in docs if isinstance(d, SemanticModelDoc)][-1]
            described = f"logical dataset {urn} of SEMANTIC_MODEL '{model.id}'"
        report.report_duplicate_entity(f"{described} is declared by {len(docs)} documents")


def _logical_dataset_urns(model: SemanticModelDoc) -> Iterable[str]:
    """Once each, even if two members share a name: only one document declares it."""
    return dict.fromkeys(urns.logical_dataset_urn(model, m) for m in model.datasets or [])


def _describe(doc: Any, urn: str) -> str:  # noqa: ANN401 -- a document of any kind
    # A container's URN is a hash: its key says more.
    identity = (
        f"platform={doc.platform}, database={doc.database}, schema={doc.schema_name}"
        if isinstance(doc, ContainerDoc)
        else urn
    )
    return f"{doc.kind} '{KIND_BY_MODEL[type(doc)].name_of(doc)}' ({identity})"
