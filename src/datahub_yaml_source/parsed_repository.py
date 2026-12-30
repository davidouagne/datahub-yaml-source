"""The documents of a scanned tree, once parsed: what loading gives and compiling takes."""

from collections.abc import Iterator
from dataclasses import dataclass, field, fields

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


@dataclass
class ParsedRepository:
    """One list per kind: the ones that `kinds.KINDS` names, not in the same order."""

    platforms: list[DataPlatformDoc] = field(default_factory=list)
    tags: list[TagDoc] = field(default_factory=list)
    glossary_nodes: list[GlossaryNodeDoc] = field(default_factory=list)
    glossary_terms: list[GlossaryTermDoc] = field(default_factory=list)
    structured_properties: list[StructuredPropertyDoc] = field(default_factory=list)
    domains: list[DomainDoc] = field(default_factory=list)
    applications: list[ApplicationDoc] = field(default_factory=list)
    containers: list[ContainerDoc] = field(default_factory=list)
    datasets: list[DatasetDoc] = field(default_factory=list)
    charts: list[ChartDoc] = field(default_factory=list)
    dashboards: list[DashboardDoc] = field(default_factory=list)
    queries: list[QueryDoc] = field(default_factory=list)
    incidents: list[IncidentDoc] = field(default_factory=list)
    documents: list[DocumentDoc] = field(default_factory=list)
    ml_feature_tables: list[MLFeatureTableDoc] = field(default_factory=list)
    ml_features: list[MLFeatureDoc] = field(default_factory=list)
    ml_primary_keys: list[MLPrimaryKeyDoc] = field(default_factory=list)
    ml_model_groups: list[MLModelGroupDoc] = field(default_factory=list)
    ml_models: list[MLModelDoc] = field(default_factory=list)
    semantic_models: list[SemanticModelDoc] = field(default_factory=list)
    metrics: list[MetricDoc] = field(default_factory=list)
    repositories: list[RepositoryDoc] = field(default_factory=list)
    apis: list[ApiDoc] = field(default_factory=list)
    agent_skills: list[AgentSkillDoc] = field(default_factory=list)
    ai_agents: list[AIAgentDoc] = field(default_factory=list)
    services: list[ServiceDoc] = field(default_factory=list)
    data_products: list[DataProductDoc] = field(default_factory=list)
    data_flows: list[DataFlowDoc] = field(default_factory=list)
    data_jobs: list[DataJobDoc] = field(default_factory=list)
    data_process_instances: list[DataProcessInstanceDoc] = field(default_factory=list)
    assertions: list[AssertionDoc] = field(default_factory=list)
    raw_aspects: list[RawAspectDoc] = field(default_factory=list)

    def all_documents(self) -> Iterator[object]:
        """Every document of the repository, kind by kind (raw aspects included)."""
        for kind in fields(self):
            yield from getattr(self, kind.name)
