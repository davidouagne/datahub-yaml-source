"""The declaration of each `kind`, once: its model, its builder, how a message names one of
its documents, and the order its documents are emitted in.

Loading, emission, counting and both documentation generators read `KINDS`. A few lists
stay written by hand, because mypy couldn't check them otherwise: the `EntityDoc` union,
the lists of `ParsedRepository` and the counters of `YamlSourceReport`.
`tests/unit/test_kinds.py` checks that they match. The URN that a document declares is in
`duplicate_entities`, the only one to need it.

This module imports every builder, so none of `models`, `parsed_repository` and `urns`,
which the builders import, may import it or `loader`.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from datahub.ingestion.api.workunit import MetadataWorkUnit
from pydantic import BaseModel

from datahub_yaml_source.builders.application import build_application
from datahub_yaml_source.builders.assertion import build_assertion
from datahub_yaml_source.builders.chart import build_chart
from datahub_yaml_source.builders.container import build_container, containers_parents_first
from datahub_yaml_source.builders.dashboard import build_dashboard
from datahub_yaml_source.builders.data_flow_job import build_data_flow, build_data_job
from datahub_yaml_source.builders.data_process_instance import build_data_process_instance
from datahub_yaml_source.builders.data_product import build_data_product
from datahub_yaml_source.builders.dataset import build_dataset
from datahub_yaml_source.builders.document import build_document
from datahub_yaml_source.builders.domain import build_domain, domains_parents_first
from datahub_yaml_source.builders.glossary import build_glossary_node, build_glossary_term
from datahub_yaml_source.builders.incident import build_incident
from datahub_yaml_source.builders.ml import (
    build_ml_feature,
    build_ml_feature_table,
    build_ml_model,
    build_ml_model_group,
    build_ml_primary_key,
)
from datahub_yaml_source.builders.platform import build_data_platform
from datahub_yaml_source.builders.query import build_query
from datahub_yaml_source.builders.raw_aspect import build_raw_aspect
from datahub_yaml_source.builders.semantic import build_metric, build_semantic_model
from datahub_yaml_source.builders.software import (
    build_agent_skill,
    build_ai_agent,
    build_api,
    build_repository,
    build_service,
)
from datahub_yaml_source.builders.structured_property import build_structured_property
from datahub_yaml_source.builders.tag import build_tag
from datahub_yaml_source.models import (
    RAW_ASPECT_MODELS,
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
from datahub_yaml_source.urns import ReferenceIndex
from datahub_yaml_source.yaml_source_report import YamlSourceReport

Doc = TypeVar("Doc", bound=BaseModel)

Builder = Callable[[Doc, ReferenceIndex, YamlSourceReport], Iterable[MetadataWorkUnit]]


@dataclass(frozen=True)
class Kind(Generic[Doc]):
    name: str
    model: type[Doc]
    documents: str  # The list of `ParsedRepository` that holds them.
    name_of: Callable[[Doc], str]  # How messages name a document.
    build: Builder[Doc]
    # Order among the documents of this kind. None: as loaded.
    sort: Callable[[list[Doc]], list[Doc]] | None = None

    @property
    def counter(self) -> str:
        """The field of `YamlSourceReport` that counts them."""
        return f"{self.documents}_scanned"


def _document_only(build: Callable[[Doc], Iterable[MetadataWorkUnit]]) -> Builder[Doc]:
    """For a builder that takes only the document: it looks nothing up and reports nothing."""
    return lambda doc, _index, _report: build(doc)


# In emission order: parents before children. Other references may point to a later kind: a
# URN doesn't need its entity to be emitted. Not annotated here, so that mypy checks each
# builder against its model.
_ENTITY_KINDS = (
    Kind(
        "DATA_PLATFORM",
        DataPlatformDoc,
        "platforms",
        lambda doc: doc.name,
        _document_only(build_data_platform),
    ),
    Kind("TAG", TagDoc, "tags", lambda doc: doc.name, build_tag),
    Kind(
        "GLOSSARY_NODE", GlossaryNodeDoc, "glossary_nodes", lambda doc: doc.id, build_glossary_node
    ),
    Kind(
        "GLOSSARY_TERM", GlossaryTermDoc, "glossary_terms", lambda doc: doc.id, build_glossary_term
    ),
    Kind(
        "STRUCTURED_PROPERTY",
        StructuredPropertyDoc,
        "structured_properties",
        lambda doc: doc.qualifiedName,
        _document_only(build_structured_property),
    ),
    Kind(
        "DOMAIN",
        DomainDoc,
        "domains",
        lambda doc: doc.id,
        build_domain,
        sort=domains_parents_first,
    ),
    Kind("APPLICATION", ApplicationDoc, "applications", lambda doc: doc.id, build_application),
    Kind(
        "CONTAINER",
        ContainerDoc,
        "containers",
        lambda doc: doc.name,
        build_container,
        sort=containers_parents_first,
    ),
    Kind("DATASET", DatasetDoc, "datasets", lambda doc: doc.name, build_dataset),
    Kind("CHART", ChartDoc, "charts", lambda doc: doc.name, build_chart),
    Kind("DASHBOARD", DashboardDoc, "dashboards", lambda doc: doc.name, build_dashboard),
    Kind("QUERY", QueryDoc, "queries", lambda doc: doc.id, build_query),
    Kind("INCIDENT", IncidentDoc, "incidents", lambda doc: doc.id, build_incident),
    Kind("DOCUMENT", DocumentDoc, "documents", lambda doc: doc.id, build_document),
    # Before MLFEATURE_TABLE, which refers to both.
    Kind(
        "MLFEATURE",
        MLFeatureDoc,
        "ml_features",
        lambda doc: f"{doc.featureNamespace}.{doc.name}",
        build_ml_feature,
    ),
    Kind(
        "MLPRIMARY_KEY",
        MLPrimaryKeyDoc,
        "ml_primary_keys",
        lambda doc: f"{doc.featureNamespace}.{doc.name}",
        build_ml_primary_key,
    ),
    Kind(
        "MLFEATURE_TABLE",
        MLFeatureTableDoc,
        "ml_feature_tables",
        lambda doc: doc.name,
        build_ml_feature_table,
    ),
    Kind(
        "MLMODEL_GROUP",
        MLModelGroupDoc,
        "ml_model_groups",
        lambda doc: doc.name,
        build_ml_model_group,
    ),
    Kind("MLMODEL", MLModelDoc, "ml_models", lambda doc: doc.name, build_ml_model),
    # Before METRIC, whose SDK constructor requires `semantic_model=`.
    Kind(
        "SEMANTIC_MODEL",
        SemanticModelDoc,
        "semantic_models",
        lambda doc: doc.id,
        build_semantic_model,
    ),
    Kind("METRIC", MetricDoc, "metrics", lambda doc: doc.id, build_metric),
    # REPOSITORY, API and AGENT_SKILL before AI_AGENT and SERVICE, which may refer to them.
    Kind("REPOSITORY", RepositoryDoc, "repositories", lambda doc: doc.id, build_repository),
    Kind("API", ApiDoc, "apis", lambda doc: doc.id, build_api),
    Kind("AGENT_SKILL", AgentSkillDoc, "agent_skills", lambda doc: doc.id, build_agent_skill),
    Kind("AI_AGENT", AIAgentDoc, "ai_agents", lambda doc: doc.id, build_ai_agent),
    Kind("SERVICE", ServiceDoc, "services", lambda doc: doc.id, build_service),
    Kind("DATA_PRODUCT", DataProductDoc, "data_products", lambda doc: doc.id, build_data_product),
    Kind("DATA_FLOW", DataFlowDoc, "data_flows", lambda doc: doc.flowId, build_data_flow),
    Kind("DATA_JOB", DataJobDoc, "data_jobs", lambda doc: doc.jobId, build_data_job),
    Kind(
        "DATA_PROCESS_INSTANCE",
        DataProcessInstanceDoc,
        "data_process_instances",
        lambda doc: doc.id,
        _document_only(build_data_process_instance),
    ),
    Kind("ASSERTION", AssertionDoc, "assertions", lambda doc: doc.id, build_assertion),
)

# What a document's `kind` may be.
ENTITY_KINDS: tuple[Kind[Any], ...] = _ENTITY_KINDS

# Has no `kind`: a document is one when it has an `aspectName`, which gives its own model
# (`RAW_ASPECT_MODELS`). The name is for messages.
RAW_ASPECT = Kind(
    "RAW_ASPECT", RawAspectDoc, "raw_aspects", lambda doc: doc.aspectName, build_raw_aspect
)

# Everything a file may hold, in emission order.
KINDS: tuple[Kind[Any], ...] = (*ENTITY_KINDS, RAW_ASPECT)

KIND_BY_MODEL: dict[type[BaseModel], Kind[Any]] = {
    **{kind.model: kind for kind in ENTITY_KINDS},
    **dict.fromkeys(RAW_ASPECT_MODELS.values(), RAW_ASPECT),
}
