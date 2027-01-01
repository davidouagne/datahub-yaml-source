"""Shared helpers used across builders/*.py."""

from collections.abc import Callable, Iterable, Iterator
from typing import Any, Literal, NamedTuple

from datahub.emitter.mce_builder import make_schema_field_urn
from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    ApplicationsClass,
    ArrayTypeClass,
    AuditStampClass,
    BooleanTypeClass,
    BytesTypeClass,
    DataPlatformInstanceClass,
    DateTypeClass,
    DeprecationClass,
    DomainsClass,
    EnumTypeClass,
    FineGrainedLineageClass,
    FineGrainedLineageDownstreamTypeClass,
    FineGrainedLineageUpstreamTypeClass,
    FixedTypeClass,
    GlobalTagsClass,
    GlossaryTermAssociationClass,
    GlossaryTermsClass,
    InstitutionalMemoryClass,
    InstitutionalMemoryMetadataClass,
    MapTypeClass,
    NullTypeClass,
    NumberTypeClass,
    OwnerClass,
    OwnershipClass,
    RecordTypeClass,
    SchemaFieldDataTypeClass,
    StringTypeClass,
    StructuredPropertiesClass,
    StructuredPropertyValueAssignmentClass,
    SubTypesClass,
    TagAssociationClass,
    TimeTypeClass,
    UnionTypeClass,
    _Aspect,
)

from datahub_yaml_source.models import (
    COLUMN_TYPES,
    FineGrainedLineageDoc,
    HasApplications,
    HasDeprecation,
    HasDomain,
    HasLinks,
    HasOwners,
    HasStructuredProps,
    HasSubTypes,
    HasTags,
    HasTerms,
    OwnerEntry,
    normalize_owners,
    normalize_sub_types,
)
from datahub_yaml_source.references import References
from datahub_yaml_source.structured_values import emitted_value, values_of
from datahub_yaml_source.urns import (
    ReferenceIndex,
    data_platform_instance_urn,
    data_platform_urn,
    dataset_urn,
    owner_urn,
)
from datahub_yaml_source.yaml_source_report import YamlSourceReport

DEFAULT_ACTOR_URN = "urn:li:corpuser:datahub"
ZERO_AUDIT_STAMP = AuditStampClass(time=0, actor=DEFAULT_ACTOR_URN)

# Every value is one of the classes `SchemaFieldDataTypeClass(type=...)` accepts;
# the explicit union keeps that guarantee visible to the type checker.
_SchemaNativeType = (
    type[NumberTypeClass]
    | type[StringTypeClass]
    | type[BooleanTypeClass]
    | type[DateTypeClass]
    | type[TimeTypeClass]
    | type[BytesTypeClass]
    | type[RecordTypeClass]
    | type[ArrayTypeClass]
    | type[MapTypeClass]
    | type[UnionTypeClass]
    | type[EnumTypeClass]
    | type[FixedTypeClass]
    | type[NullTypeClass]
)

# One per `COLUMN_TYPES`.
_TYPE_MAP: dict[str, _SchemaNativeType] = {
    "number": NumberTypeClass,
    "string": StringTypeClass,
    "boolean": BooleanTypeClass,
    "date": DateTypeClass,
    "time": TimeTypeClass,
    "bytes": BytesTypeClass,
    "record": RecordTypeClass,
    "array": ArrayTypeClass,
    "map": MapTypeClass,
    "union": UnionTypeClass,
    "enum": EnumTypeClass,
    "fixed": FixedTypeClass,
    "null": NullTypeClass,  # Says that the type is unknown on purpose.
}


class ColumnRef(NamedTuple):
    """A column a document names, with the dataset it says the column is in."""

    dataset_urn: str
    field_path: str


def schema_field_data_type(source_type: str) -> SchemaFieldDataTypeClass:
    """`NullType` for an unknown type: `report_unknown_column_types()` reports it."""
    type_cls = _TYPE_MAP.get(source_type.lower(), NullTypeClass)
    return SchemaFieldDataTypeClass(type=type_cls())


def build_ownership_aspect(owners: list[OwnerEntry]) -> OwnershipClass | None:
    """The `ownership` aspect, with every owner."""
    if not owners:
        return None
    return OwnershipClass(
        owners=[OwnerClass(owner=owner_urn(o.owner), type=o.type) for o in owners]
    )


def stringify_custom_properties(properties: dict[str, Any] | None) -> dict[str, str] | None:
    """customProperties aspects require Dict[str, str]; coerce non-str values."""
    if not properties:
        return None
    return {k: v if isinstance(v, str) else str(v) for k, v in properties.items()}


def build_fine_grained_lineage_list(
    fgl_docs: list[FineGrainedLineageDoc] | None,
) -> list[FineGrainedLineageClass] | None:
    if not fgl_docs:
        return None
    return [
        FineGrainedLineageClass(
            upstreamType=FineGrainedLineageUpstreamTypeClass.FIELD_SET,
            downstreamType=FineGrainedLineageDownstreamTypeClass.FIELD,
            # `upstream` is absent for e.g. `operation: CONSTANT` -- a literal
            # value assigned to the downstream field with no source column.
            upstreams=(
                [make_schema_field_urn(dataset_urn(fg.upstream), fg.upstream.fieldPath)]
                if fg.upstream is not None
                else []
            ),
            downstreams=[
                make_schema_field_urn(dataset_urn(fg.downstream), fg.downstream.fieldPath)
            ],
            transformOperation=fg.operation,
            confidenceScore=fg.confidence,
        )
        for fg in fgl_docs
    ]


def fine_grained_lineage_columns(
    fgl_docs: list[FineGrainedLineageDoc] | None,
) -> list[ColumnRef]:
    """Every column the edges name, for `report_unknown_columns()`."""
    return [
        ColumnRef(dataset_urn(ref), ref.fieldPath)
        for fg in fgl_docs or []
        for ref in (fg.upstream, fg.downstream)
        if ref is not None
    ]


def report_unknown_columns(
    columns: Iterable[ColumnRef], index: ReferenceIndex, report: YamlSourceReport, context: str
) -> None:
    """Report the columns missing from the declared schema of their dataset, in one
    entry per dataset.

    A dataset that isn't declared, or has no schema, may be described by another
    source: its columns can't be checked.
    """
    missing: dict[str, list[str]] = {}
    for urn, field_path in columns:
        if index.has_dataset_schema(urn) and not index.has_dataset_field(urn, field_path):
            paths = missing.setdefault(urn, [])
            if field_path not in paths:
                paths.append(field_path)
    for urn, paths in missing.items():
        report.report_unknown_columns(
            f"{context} names column(s) {', '.join(repr(p) for p in paths)} not declared on {urn}"
        )


def report_unknown_column_types(
    types: Iterable[tuple[str, str]], report: YamlSourceReport, context: str
) -> None:
    """Report, in one entry, the columns whose type isn't known. `types`: the path and the
    type of each column, as written."""
    unknown = [f"'{path}' ({type_})" for path, type_ in types if type_.lower() not in COLUMN_TYPES]
    if unknown:
        report.report_unknown_column_types(
            f"{context} has column(s) of an unknown type: {', '.join(unknown)}"
        )


def mcp_workunit(entity_urn: str, aspect: _Aspect) -> MetadataWorkUnit:
    return MetadataChangeProposalWrapper(entityUrn=entity_urn, aspect=aspect).as_workunit()


def build_data_platform_instance_aspect(
    platform: str | None, instance: str | None
) -> DataPlatformInstanceClass | None:
    """For the software/AI catalog kinds (SERVICE/API/REPOSITORY/AI_AGENT/AGENT_SKILL,
    Phase 5C): their URNs are a bare id with no platform component, so this is the
    only way to say "this repository lives on GitLab" / "this service runs on
    cluster X". No `Has*` mixin carries this -- it isn't shared by any other kind
    in the connector -- so it's built directly by each Phase 5C builder rather
    than by `common_sdk_kwargs()`/`common_aspect_mcps()`."""
    if not platform:
        return None
    return DataPlatformInstanceClass(
        platform=data_platform_urn(platform),
        instance=data_platform_instance_urn(platform, instance),
    )


# --- Cross-cutting aspects ----------------------------------------------------
#
# One function per aspect, given a document that has the aspect's `Has*` mixin (see
# models.py). It returns None when the document sets nothing. All take
# `refs`, needed or not, so that `_COMMON_ASPECTS` can call them the same way.


def _ownership(doc: HasOwners, refs: References) -> OwnershipClass | None:
    return build_ownership_aspect(normalize_owners(doc.owners))


def _global_tags(doc: HasTags, refs: References) -> GlobalTagsClass | None:
    if not doc.tags:
        return None
    return GlobalTagsClass(tags=[TagAssociationClass(tag=refs.tag(name)) for name in doc.tags])


def _glossary_terms(doc: HasTerms, refs: References) -> GlossaryTermsClass | None:
    if not doc.glossaryTerms:
        return None
    return GlossaryTermsClass(
        terms=[
            GlossaryTermAssociationClass(urn=refs.glossary_term(term_id))
            for term_id in doc.glossaryTerms
        ],
        auditStamp=ZERO_AUDIT_STAMP,
    )


def _domains(doc: HasDomain, refs: References) -> DomainsClass | None:
    if not doc.domains:
        return None
    return DomainsClass(domains=[refs.domain(doc.domains)])


def _institutional_memory(doc: HasLinks, refs: References) -> InstitutionalMemoryClass | None:
    if not doc.links:
        return None
    return InstitutionalMemoryClass(
        elements=[
            InstitutionalMemoryMetadataClass(
                url=link.url,
                description=link.description or link.url,
                createStamp=ZERO_AUDIT_STAMP,
            )
            for link in doc.links
        ]
    )


def _sub_types(doc: HasSubTypes, refs: References) -> SubTypesClass | None:
    sub_types = normalize_sub_types(doc.subTypes)
    return SubTypesClass(typeNames=sub_types) if sub_types else None


def _applications(doc: HasApplications, refs: References) -> ApplicationsClass | None:
    if not doc.applications:
        return None
    return ApplicationsClass(applications=[refs.application(app) for app in doc.applications])


def _deprecation(doc: HasDeprecation, refs: References) -> DeprecationClass | None:
    dep = doc.deprecation
    if dep is None:
        return None
    return DeprecationClass(
        deprecated=dep.deprecated,
        # `Deprecation.pdl` declares `note: string` as required, not optional,
        # despite the generated Python stub's `Optional[str]` hint -- passing
        # `None` here parses fine but fails MCP.validate()'s Avro schema
        # check at emit time, silently taking down the whole ingestion run.
        note=dep.note or "",
        decommissionTime=dep.decommissionTime,
        actor=owner_urn(dep.actor) if dep.actor else DEFAULT_ACTOR_URN,
    )


def _structured_properties(
    doc: HasStructuredProps, refs: References
) -> StructuredPropertiesClass | None:
    """Always built directly (never via the SDK's `structured_properties=` kwarg,
    nor `gen_containers()`'s `structured_properties=` kwarg): both of those call
    `HasStructuredProperties.set_structured_property()` / a single-value UPSERT
    path, which either stamps a non-deterministic `datetime.now()` audit stamp
    or silently drops all but one value for a MULTIPLE-cardinality property."""
    if not doc.structuredProperties:
        return None
    # Built even if it is left out, for the references that it reports.
    aspect = StructuredPropertiesClass(
        properties=[
            StructuredPropertyValueAssignmentClass(
                propertyUrn=refs.structured_property(qualified_name),
                values=[emitted_value(v) for v in values_of(value)],
            )
            for qualified_name, value in doc.structuredProperties.items()
        ]
    )
    return None if refs.leaves_out(doc.structuredProperties) else aspect


#: The cross-cutting aspects, as `native=` and `skip=` name them. A `Literal`, so that
#: mypy rejects any other name.
CommonAspect = Literal[
    "owners",
    "tags",
    "terms",
    "domain",
    "links",
    "subTypes",
    "applications",
    "deprecation",
    "structuredProperties",
]

# The mixin a document needs to have the aspect, and what computes it from there.
_COMMON_ASPECTS: dict[CommonAspect, tuple[type, Callable[[Any, References], _Aspect | None]]] = {
    "owners": (HasOwners, _ownership),
    "tags": (HasTags, _global_tags),
    "terms": (HasTerms, _glossary_terms),
    "domain": (HasDomain, _domains),
    "links": (HasLinks, _institutional_memory),
    "subTypes": (HasSubTypes, _sub_types),
    "applications": (HasApplications, _applications),
    "deprecation": (HasDeprecation, _deprecation),
    "structuredProperties": (HasStructuredProps, _structured_properties),
}

# Each output has its own order, which reaches the sink: the SDK one is the table's.
_SDK_ORDER: tuple[CommonAspect, ...] = tuple(_COMMON_ASPECTS)
_MCP_ORDER: tuple[CommonAspect, ...] = (
    "owners",
    "tags",
    "terms",
    "domain",
    "applications",
    "links",
    "deprecation",
    "structuredProperties",
    "subTypes",
)

# The SDK V2 constructor argument of an aspect, and its value given the aspect. The other
# aspects never are arguments (see `common_sdk_kwargs()`).
_SDK_ARGUMENTS: dict[CommonAspect, tuple[str, Callable[[Any], object]]] = {
    "owners": ("owners", lambda aspect: [(o.owner, o.type) for o in aspect.owners]),
    "tags": ("tags", lambda aspect: [t.tag for t in aspect.tags]),
    "terms": ("terms", lambda aspect: [t.urn for t in aspect.terms]),
    "domain": ("domain", lambda aspect: aspect.domains[0]),
    "links": ("links", lambda aspect: aspect.elements),
    "subTypes": ("subtype", lambda aspect: aspect.typeNames[0]),
}

#: Every SDK V2 entity class in this connector accepts all six as constructor
#: kwargs (Dataset, DataFlow, DataJob) -- the default for `native=`.
FULL_NATIVE_KWARGS: frozenset[CommonAspect] = frozenset(_SDK_ARGUMENTS)


def _common_aspects(
    doc: object, refs: References, names: Iterable[CommonAspect]
) -> Iterator[tuple[CommonAspect, _Aspect | None]]:
    """Each named aspect that the kind of `doc` allows, None if `doc` doesn't set it.

    Based on which `Has*` mixins `doc` inherited, so a kind automatically gets whatever
    the entity registry allows it and nothing else."""
    for name in names:
        mixin, compute = _COMMON_ASPECTS[name]
        if isinstance(doc, mixin):
            yield name, compute(doc, refs)


def common_sdk_kwargs(
    doc: object,
    index: ReferenceIndex,
    report: YamlSourceReport,
    context: str,
    *,
    native: frozenset[CommonAspect] = FULL_NATIVE_KWARGS,
) -> dict[str, Any]:
    """Cross-cutting aspect kwargs for an SDK V2-backed kind.

    Not every SDK V2 entity wrapper implements the same `Has*` mixins as the
    next one -- e.g. `Tag` has no `tags=`/`terms=`/`domain=`/`links=`/`subtype=`
    at all, and `GlossaryNode`/`GlossaryTerm` support only some of them
    (verified by inspecting each class's actual `__mro__`). `native` names
    which of owners/tags/terms/domain/links/subTypes the *target* SDK
    constructor genuinely accepts; a mixin the document has but the target
    class doesn't natively support still gets its aspect emitted -- just via
    `extra_aspects` as a standalone aspect instead of a constructor kwarg.

    `applications`, `deprecation`, and `structuredProperties` are never
    constructor kwargs regardless of `native`: the SDK has no
    `applications=`/`deprecation=` kwarg on any entity, and its
    `structured_properties=` kwarg routes through
    `HasStructuredProperties.set_structured_property()`, which stamps a
    non-deterministic `datetime.now()` audit stamp (see
    `_structured_properties()`).
    """
    kwargs: dict[str, Any] = {}
    extra_aspects: list[Any] = []
    refs = References(index, report, context)
    for name, aspect in _common_aspects(doc, refs, _SDK_ORDER):
        # `subtype=` stores a single typeName, and subtypes are additive: dropping all but
        # the first would be a silent bug.
        several_subtypes = isinstance(aspect, SubTypesClass) and len(aspect.typeNames) > 1
        if name in native and name in _SDK_ARGUMENTS and not several_subtypes:
            argument, to_argument = _SDK_ARGUMENTS[name]
            kwargs[argument] = None if aspect is None else to_argument(aspect)
        elif aspect is not None:
            extra_aspects.append(aspect)

    kwargs["extra_aspects"] = extra_aspects or None
    return kwargs


def common_aspect_mcps(  # noqa: PLR0913
    entity_urn: str,
    doc: object,
    index: ReferenceIndex,
    report: YamlSourceReport,
    context: str,
    *,
    skip: frozenset[CommonAspect] = frozenset(),
) -> Iterable[MetadataWorkUnit]:
    """Cross-cutting aspects as standalone follow-up MCPs, for raw-MCP kinds
    (DOMAIN, APPLICATION, DATA_PRODUCT, ASSERTION) and for CONTAINER, which
    gets some of these natively from `gen_containers()` and needs the rest
    (`skip=` names which ones `gen_containers()` already handled) emitted here.

    `entity_urn, doc, index, report, context` is this connector's standard
    cross-cutting-aspect argument bundle (see every `builders/*.py` build_*
    function) plus the `skip=` this specific cross-cutting helper needs --
    the argument list *is* the interface here, not accidental complexity.
    """
    refs = References(index, report, context)
    names = [name for name in _MCP_ORDER if name not in skip]
    for name, aspect in _common_aspects(doc, refs, names):
        if aspect is not None:
            yield mcp_workunit(entity_urn, aspect)
        elif (
            name == "structuredProperties"
            and isinstance(doc, HasStructuredProps)
            and doc.structuredProperties
        ):
            report.record_left_out(entity_urn)
