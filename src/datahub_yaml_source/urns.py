"""URN / ContainerKey construction and cross-file reference resolution.

Every function here is a pure, deterministic translation from a YAML
reference (platform/name/env, or a natural id) to a DataHub URN or
ContainerKey. Building a URN never fails due to a missing declaration
elsewhere in the repository -- DataHub URNs are just structured strings.

`ReferenceIndex` is the separate piece that answers "was this thing actually
declared somewhere in the repository?", used by builders to decide whether to
emit a warning about a dangling reference (e.g. a `tags: [nope]` pointing at
a tag that was never declared as its own `TAG` document).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Container, Iterable, Sequence
from typing import Protocol, TypeVar
from urllib.parse import unquote

from datahub.emitter.mce_builder import (
    make_data_platform_urn,
    make_dataplatform_instance_urn,
    make_dataset_urn_with_platform_instance,
    make_domain_urn,
    make_user_urn,
)
from datahub.emitter.mcp_builder import ContainerKey, DatabaseKey, SchemaKey
from datahub.metadata.urns import (
    AgentSkillUrn,
    AiAgentUrn,
    ApiUrn,
    ApplicationUrn,
    ChartUrn,
    DashboardUrn,
    DataFlowUrn,
    DataJobUrn,
    DataProcessInstanceUrn,
    DataProductUrn,
    DocumentUrn,
    GlossaryNodeUrn,
    GlossaryTermUrn,
    IncidentUrn,
    MetricUrn,
    MlFeatureTableUrn,
    MlFeatureUrn,
    MlModelGroupUrn,
    MlModelUrn,
    MlPrimaryKeyUrn,
    QueryUrn,
    RepositoryUrn,
    SemanticModelUrn,
    ServiceUrn,
    StructuredPropertyUrn,
    TagUrn,
)
from datahub.utilities.urns.error import InvalidUrnError

from datahub_yaml_source.models import (
    ContainerRef,
    DataFlowJobRef,
    DataFlowRef,
    MLModelGroupRef,
    SemanticModelDatasetDoc,
    SemanticModelDoc,
)
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.structured_values import PropertyRule, wrong_allowed_values

T = TypeVar("T")


def _passthrough_if_urn(value: str, build: Callable[[str], str]) -> str:
    if value.startswith("urn:li:"):
        return value
    return build(value)


# Structural types: the URN helpers only read a handful of fields, and both the
# `*Ref` reference models and the full `*Doc` documents carry them. Typing the
# helpers against these Protocols lets a builder pass whichever it already holds
# without a conversion step (see _PLANNING.md "reference-resolution strategy").
class _DatasetKeyLike(Protocol):
    platform: str
    name: str
    instance: str | None

    # Read-only, so that the closed list of the models matches.
    @property
    def env(self) -> str: ...


class _MLFeatureKeyLike(Protocol):
    featureNamespace: str
    name: str


class _PlatformNameLike(Protocol):
    platform: str
    name: str


class _PlatformInstanceNameLike(Protocol):
    platform: str
    instance: str | None
    name: str


class _PlatformNameEnvLike(Protocol):
    platform: str
    name: str

    # Read-only, so that the closed list of the models matches.
    @property
    def env(self) -> str: ...


class _PlatformPathIdLike(Protocol):
    platform: str
    path: str
    id: str


def dataset_urn(ref: _DatasetKeyLike) -> str:
    return make_dataset_urn_with_platform_instance(
        platform=ref.platform,
        name=ref.name,
        platform_instance=ref.instance,
        env=ref.env,
    )


def semantic_model_dataset_name(doc: SemanticModelDoc, member: SemanticModelDatasetDoc) -> str:
    """The name of a logical dataset of a SEMANTIC_MODEL, on the model's platform."""
    return member.name or f"{doc.path}/{doc.id}.{member.alias}"


# Not `DatasetUrn.from_string()`, which raises on a URN string a document got wrong.
_DATASET_URN_PATTERN = re.compile(r"urn:li:dataset:\(urn:li:dataPlatform:([^,]+),(.*),[^,]+\)")


def is_dataset_urn(value: str) -> bool:
    return _DATASET_URN_PATTERN.fullmatch(value) is not None


def dataset_label(urn: str) -> str:
    """`<platform>:<name>`, what `external_datasets` is matched against.

    The name is as a document writes it: URNs percent-encode `,`, `(` and `)`.
    """
    match = _DATASET_URN_PATTERN.fullmatch(urn)
    if match is None:
        return urn
    name = re.sub("%2C|%28|%29", lambda encoded: unquote(encoded[0]), match[2])
    return f"{match[1]}:{name}"


def container_key(ref: ContainerRef) -> ContainerKey:
    """Build the ContainerKey for a container reference.

    `instance` is deliberately never passed through to the key, regardless of
    what the YAML declares. Confirmed against three real container GUIDs from
    a production DataHub instance (the `postgres`/`semantic_layer` database
    container, its `public` schema container, and a dataset's `container:`
    reference to that same schema): none of them include `instance` in the
    hash, even when `instance` is explicitly declared in the YAML. In this
    system, `instance` is only ever used for the separate
    `dataPlatformInstance` *aspect* (display/filtering) -- it is never part
    of a container's identity.

    We use DataHub's plain, unmodified `DatabaseKey`/`SchemaKey` classes
    (rather than a subclass overriding `guid_dict()`) so that the SDK's own
    `ContainerKey.parent_key()` reflection -- used to build multi-level browse
    paths when a bare `ContainerKey` is passed as `parent_container=` --
    keeps working. That reflection walks `self.__class__.__bases__`, which
    breaks if the class isn't exactly `SchemaKey`/`DatabaseKey`.

    See `test_container_urn_matches_known_production_guid_*` and
    `test_container_urn_ignores_instance_entirely` in `tests/unit/test_urns.py`.
    """
    if ref.database is None:
        raise ValueError(f"Container reference for platform={ref.platform!r} is missing 'database'")
    if ref.schema_name is not None:
        return SchemaKey(
            platform=ref.platform,
            env=ref.env,
            database=ref.database,
            schema=ref.schema_name,
        )
    return DatabaseKey(
        platform=ref.platform,
        env=ref.env,
        database=ref.database,
    )


def container_urn(ref: ContainerRef) -> str:
    return container_key(ref).as_urn()


def chart_urn(ref: _PlatformInstanceNameLike) -> str:
    """Accepts a `ChartRef` or a `ChartDoc`. `create_from_ids()` is what the SDK's own
    `Chart` uses: it puts the instance in the URN."""
    return ChartUrn.create_from_ids(ref.platform, ref.name, ref.instance).urn()


def dashboard_urn(ref: _PlatformInstanceNameLike) -> str:
    """Accepts a `DashboardRef` or a `DashboardDoc`, like `chart_urn()`."""
    return DashboardUrn.create_from_ids(ref.platform, ref.name, ref.instance).urn()


def tag_urn(name: str) -> str:
    return _passthrough_if_urn(name, lambda v: TagUrn(v).urn())


def glossary_term_urn(term_id: str) -> str:
    return _passthrough_if_urn(term_id, lambda v: GlossaryTermUrn(v).urn())


def query_urn(query_id: str) -> str:
    return _passthrough_if_urn(query_id, lambda v: QueryUrn(v).urn())


def incident_urn(incident_id: str) -> str:
    return _passthrough_if_urn(incident_id, lambda v: IncidentUrn(v).urn())


def document_urn(document_id: str) -> str:
    return _passthrough_if_urn(document_id, lambda v: DocumentUrn(v).urn())


def ml_feature_table_urn(ref: _PlatformNameLike) -> str:
    """Accepts anything with `platform`/`name` -- an `MLFeatureTableDoc` itself, or a
    future dedicated ref type, should one ever be needed."""
    return MlFeatureTableUrn(ref.platform, ref.name).urn()


def ml_feature_urn(ref: _MLFeatureKeyLike) -> str:
    return MlFeatureUrn(ref.featureNamespace, ref.name).urn()


def ml_primary_key_urn(ref: _MLFeatureKeyLike) -> str:
    return MlPrimaryKeyUrn(ref.featureNamespace, ref.name).urn()


def ml_model_group_urn(ref: MLModelGroupRef) -> str:
    return MlModelGroupUrn(ref.platform, ref.name, ref.env).urn()


def ml_model_urn(ref: _PlatformNameEnvLike) -> str:
    """Accepts anything with `platform`/`name`/`env` -- an `MLModelDoc` itself, or a
    future dedicated ref type."""
    return MlModelUrn(ref.platform, ref.name, ref.env).urn()


def semantic_model_urn(ref: _PlatformPathIdLike) -> str:
    """Accepts anything with `platform`/`path`/`id` -- a `SemanticModelDoc` itself, or a
    `SemanticModelRef`."""
    return SemanticModelUrn(ref.platform, ref.path, ref.id).urn()


def metric_urn(ref: _PlatformPathIdLike) -> str:
    """Accepts anything with `platform`/`path`/`id` -- a `MetricDoc` itself, or a
    `MetricRef`."""
    return MetricUrn(ref.platform, ref.path, ref.id).urn()


def repository_urn(repository_id: str) -> str:
    return _passthrough_if_urn(repository_id, lambda v: RepositoryUrn(v).urn())


def api_urn(api_id: str) -> str:
    return _passthrough_if_urn(api_id, lambda v: ApiUrn(v).urn())


def agent_skill_urn(skill_id: str) -> str:
    return _passthrough_if_urn(skill_id, lambda v: AgentSkillUrn(v).urn())


def ai_agent_urn(agent_id: str) -> str:
    return _passthrough_if_urn(agent_id, lambda v: AiAgentUrn(v).urn())


def service_urn(service_id: str) -> str:
    return _passthrough_if_urn(service_id, lambda v: ServiceUrn(v).urn())


def data_platform_instance_urn(platform_name: str, instance: str | None) -> str | None:
    if not instance:
        return None
    return make_dataplatform_instance_urn(platform_name, instance)


def glossary_node_urn(node_id: str) -> str:
    return _passthrough_if_urn(node_id, lambda v: GlossaryNodeUrn(v).urn())


def domain_urn(domain_id: str) -> str:
    return _passthrough_if_urn(domain_id, make_domain_urn)


def application_urn(app_id: str) -> str:
    return _passthrough_if_urn(app_id, lambda v: ApplicationUrn(v).urn())


def data_platform_urn(platform_name: str) -> str:
    return make_data_platform_urn(platform_name)


def structured_property_urn(qualified_name: str) -> str:
    return _passthrough_if_urn(qualified_name, lambda v: StructuredPropertyUrn(v).urn())


def data_flow_urn(ref: DataFlowRef) -> str:
    return DataFlowUrn(ref.orchestrator, ref.flowId, ref.cluster).urn()


def data_job_urn(ref: DataFlowJobRef) -> str:
    flow_urn = DataFlowUrn(ref.orchestrator, ref.flowId, ref.cluster)
    return DataJobUrn(flow_urn, ref.jobId).urn()


def data_product_urn(product_id: str) -> str:
    return _passthrough_if_urn(product_id, lambda v: DataProductUrn(v).urn())


def data_process_instance_urn(instance_id: str) -> str:
    return _passthrough_if_urn(instance_id, lambda v: DataProcessInstanceUrn(v).urn())


def owner_urn(owner: str) -> str:
    """Owners are always treated as corpusers unless already a full URN."""
    return _passthrough_if_urn(owner, make_user_urn)


def container_natural_key(ref: ContainerRef) -> tuple[str, str, str | None]:
    """Hashable natural-key tuple identifying a container, for lookups/sorting.

    Deliberately excludes `instance` and `env`, mirroring `container_key()`'s
    GUID computation -- two container declarations that differ only by
    `instance` (or `env`) resolve to the same URN, so they must also be
    considered "the same" here, or `ReferenceIndex.has_container()` would
    raise false dangling-reference warnings for perfectly valid links.
    """
    return (ref.platform, ref.database or "", ref.schema_name)


def by_urn(build_urn: Callable[[T], str], items: Iterable[T]) -> dict[str, T]:
    """Each item under its URN (the last one, if several have the same), without those
    whose URN can't be computed, such as one with an empty name.

    For what runs outside the build of each document, where they would abort the run.
    Their own document fails instead, and is reported, when it is built.
    """
    found = {}
    for item in items:
        try:
            found[build_urn(item)] = item
        except InvalidUrnError:
            continue
    return found


def _is_declared(build_urn: Callable[[str], str], reference: str, declared: Container[str]) -> bool:
    try:
        return build_urn(reference) in declared
    except InvalidUrnError:
        return False


def logical_dataset_urn(model: SemanticModelDoc, member: SemanticModelDatasetDoc) -> str:
    """The URN of a logical dataset of a SEMANTIC_MODEL, on the model's platform."""
    return make_dataset_urn_with_platform_instance(
        platform=model.platform,
        name=semantic_model_dataset_name(model, member),
        platform_instance=model.instance,
        env=member.env,
    )


class ReferenceIndex:
    """Answers "was this reference declared in the repository?" for warnings, and
    "is this undeclared dataset expected?" (`external_datasets`).

    Entities are compared by URN, so that a name and the URN it stands for match."""

    def __init__(
        self, repository: ParsedRepository, external_datasets: Sequence[str] | None = None
    ) -> None:
        self.external_datasets_set = external_datasets is not None
        self._external_datasets = [re.compile(pattern) for pattern in external_datasets or []]
        self._tags = by_urn(tag_urn, (t.name for t in repository.tags))
        self._glossary_terms = by_urn(glossary_term_urn, (t.id for t in repository.glossary_terms))
        self._glossary_nodes = by_urn(glossary_node_urn, (n.id for n in repository.glossary_nodes))
        self._domains = by_urn(domain_urn, (d.id for d in repository.domains))
        self._applications = by_urn(application_urn, (a.id for a in repository.applications))
        self._structured_properties = by_urn(
            structured_property_urn, (p.qualifiedName for p in repository.structured_properties)
        )
        # Without the definitions that fail to build: the server won't have them.
        self._structured_property_rules = {
            urn: PropertyRule(definition)
            for urn, definition in by_urn(
                lambda p: structured_property_urn(p.qualifiedName),
                (p for p in repository.structured_properties if not wrong_allowed_values(p)),
            ).items()
        }
        self._container_keys: set[tuple[str, str, str | None]] = {
            container_natural_key(c) for c in repository.containers
        }
        # dataset URN -> its declared fieldPaths (empty set when it has no schema).
        self._dataset_fields: dict[str, set[str]] = {
            urn: {f.fieldPath for f in d.schema_block.fields} if d.schema_block else set()
            for urn, d in by_urn(dataset_urn, repository.datasets).items()
        }
        # Emitted by their SEMANTIC_MODEL, with no DATASET document of their own.
        self._logical_dataset_urns = by_urn(
            lambda logical: logical_dataset_urn(*logical),
            (
                (model, member)
                for model in repository.semantic_models
                for member in model.datasets or []
            ),
        )

    def has_tag(self, name: str) -> bool:
        return _is_declared(tag_urn, name, self._tags)

    def has_glossary_term(self, term_id: str) -> bool:
        return _is_declared(glossary_term_urn, term_id, self._glossary_terms)

    def has_glossary_node(self, node_id: str) -> bool:
        return _is_declared(glossary_node_urn, node_id, self._glossary_nodes)

    def has_domain(self, domain_id: str) -> bool:
        return _is_declared(domain_urn, domain_id, self._domains)

    def has_application(self, app_id: str) -> bool:
        return _is_declared(application_urn, app_id, self._applications)

    def has_structured_property(self, qualified_name: str) -> bool:
        return _is_declared(structured_property_urn, qualified_name, self._structured_properties)

    def structured_property_rule(self, qualified_name: str) -> PropertyRule | None:
        """What the tree lets the property have; None if it doesn't declare it, or if its
        definition is refused."""
        try:
            urn = structured_property_urn(qualified_name)
        except InvalidUrnError:  # The document that names it fails to build.
            return None
        return self._structured_property_rules.get(urn)

    def has_container(self, ref: ContainerRef) -> bool:
        return container_natural_key(ref) in self._container_keys

    def has_dataset(self, urn: str) -> bool:
        return urn in self._dataset_fields

    def is_unexpected_dataset(self, urn: str) -> bool:
        """Whether the dataset is neither described by the tree nor listed in
        `external_datasets`."""
        if urn in self._dataset_fields or urn in self._logical_dataset_urns:
            return False
        label = dataset_label(urn)
        return not any(pattern.fullmatch(label) for pattern in self._external_datasets)

    def has_dataset_schema(self, urn: str) -> bool:
        """Whether the dataset is declared with columns, so that one can be missing."""
        return bool(self._dataset_fields.get(urn))

    def has_dataset_field(self, urn: str, field_path: str) -> bool:
        return field_path in self._dataset_fields.get(urn, set())
