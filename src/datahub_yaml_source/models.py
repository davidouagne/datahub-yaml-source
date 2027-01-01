"""Pydantic document models for the YAML metadata-as-code format.

Every document in a source file is either:
  - an *entity document*, discriminated by its `kind` field, or
  - a *raw aspect document*, discriminated by the presence of an `aspectName`
    field (no `kind`).

These models only describe the on-disk shape of the YAML. Translation into
DataHub aspects/URNs happens in `datahub_yaml_source.builders.*`.
"""

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, WithJsonSchema


def _coerce_to_list(value: Any) -> Any:  # noqa: ANN401
    """Some hand-authored YAML gives a single item where a list is expected
    (e.g. `glossaryTerms: fhir:Condition` instead of `- fhir:Condition`).

    A pydantic `BeforeValidator` genuinely receives/returns Any -- the raw
    pre-validation YAML-decoded value.
    """
    if value is None or isinstance(value, list):
        return value
    return [value]


StringList = Annotated[list[str], BeforeValidator(_coerce_to_list)]

# Closed lists owned by DataHub. `tests/unit/test_closed_lists.py` compares every one, here or
# on its field, with the class of the client that has it.
Env = Literal[
    "DEV",
    "TEST",
    "QA",
    "UAT",
    "EI",
    "PRE",
    "STG",
    "NON_PROD",
    "PROD",
    "CORP",
    "RVW",
    "PRD",
    "TST",
    "SIT",
    "SBX",
    "SANDBOX",
    "CERT",
]
MLFeatureDataType = Literal[
    "USELESS",
    "NOMINAL",
    "ORDINAL",
    "BINARY",
    "COUNT",
    "TIME",
    "INTERVAL",
    "IMAGE",
    "VIDEO",
    "AUDIO",
    "TEXT",
    "MAP",
    "SEQUENCE",
    "SET",
    "CONTINUOUS",
    "BYTE",
    "UNKNOWN",
]
CalendarInterval = Literal["SECOND", "MINUTE", "HOUR", "DAY", "WEEK", "MONTH", "QUARTER", "YEAR"]
AssertionOperator = Literal[
    "BETWEEN",
    "LESS_THAN",
    "LESS_THAN_OR_EQUAL_TO",
    "GREATER_THAN",
    "GREATER_THAN_OR_EQUAL_TO",
    "EQUAL_TO",
    "NOT_EQUAL_TO",
    "NULL",
    "NOT_NULL",
    "CONTAIN",
    "END_WITH",
    "START_WITH",
    "REGEX_MATCH",
    "IN",
    "NOT_IN",
    "IS_TRUE",
    "IS_FALSE",
]
OPERATORS_WITHOUT_VALUE = frozenset({"NULL", "NOT_NULL", "IS_TRUE", "IS_FALSE"})
# Not a closed list: any other type is reported, and emitted as "null".
COLUMN_TYPES = (
    "number",
    "string",
    "boolean",
    "date",
    "time",
    "bytes",
    "record",
    "array",
    "map",
    "union",
    "enum",
    "fixed",
    "null",
)
_COLUMN_TYPE = (
    f"A DataHub schema type, in any case: {', '.join(COLUMN_TYPES)}. "
    'Write "null", in quotes, if the type is unknown.'
)
DataProcessRunStatus = Literal["STARTED", "COMPLETE"]


class OwnerEntry(BaseModel):
    owner: str
    type: Literal[
        "CUSTOM",
        "TECHNICAL_OWNER",
        "BUSINESS_OWNER",
        "DATA_STEWARD",
        "NONE",
        "DEVELOPER",
        "DATAOWNER",
        "DELEGATE",
        "PRODUCER",
        "CONSUMER",
        "STAKEHOLDER",
    ] = "TECHNICAL_OWNER"


OwnersField = OwnerEntry | list[OwnerEntry]


def normalize_owners(owners: OwnersField | None) -> list[OwnerEntry]:
    if owners is None:
        return []
    if isinstance(owners, OwnerEntry):
        return [owners]
    return owners


SubTypesField = str | list[str]


def normalize_sub_types(sub_types: SubTypesField | None) -> list[str]:
    if sub_types is None:
        return []
    if isinstance(sub_types, str):
        return [sub_types]
    return sub_types


class DatasetRef(BaseModel):
    """Reference to a dataset by its natural (platform, name, env) key."""

    platform: str
    name: str
    env: Env = "PROD"
    instance: str | None = None


class DatasetFieldRef(DatasetRef):
    fieldPath: str


class ContainerRef(BaseModel):
    """Reference to a container by its natural (platform, database, schema) key.

    Only `platform` + `database` + `schema` determine the container's URN;
    `instance` and `env` are accepted but never affect it (they're only used
    for the separate `dataPlatformInstance` aspect). See the "Container URN
    computation" section in yaml.md.
    """

    model_config = ConfigDict(populate_by_name=True)

    platform: str = Field(description="Platform of the container, e.g. 'postgres', 'duckdb', 's3'.")
    instance: str | None = Field(
        default=None, description="Platform instance name. Does not affect the container's URN."
    )
    database: str | None = None
    schema_name: str | None = Field(default=None, alias="schema")
    env: Env = Field(default="PROD", description="Does not affect the container's URN.")


class ForeignKeyDoc(BaseModel):
    """A foreign key constraint from this dataset's schema to another dataset."""

    name: str
    sourceFields: list[DatasetFieldRef] = Field(
        default_factory=list, description="Column(s) on this dataset."
    )
    foreignDataset: DatasetRef = Field(description="The dataset the foreign key points to.")
    foreignFields: list[DatasetFieldRef] = Field(
        default_factory=list, description="Column(s) on the foreign dataset."
    )


# SchemaFieldDoc / SchemaBlock are defined further below, after the Has*
# mixins -- SchemaFieldDoc needs to inherit some of them (Phase 3: column-
# level metadata).


class ViewPropertiesDoc(BaseModel):
    """The definition (usually SQL) behind a view. Pair with `subTypes: View`."""

    viewLogic: str = Field(description="The view's definition, e.g. its SELECT statement.")
    viewLanguage: str = Field(default="SQL", description="e.g. 'SQL'.")
    materialized: bool = Field(default=False, description="True for a materialized view.")
    formattedViewLogic: str | None = Field(
        default=None, description="Optional pretty-printed/formatted version of viewLogic."
    )


class FineGrainedLineageDoc(BaseModel):
    """A single column-level lineage edge."""

    upstream: DatasetFieldRef | None = Field(
        default=None,
        description="Source column. Absent for e.g. operation: CONSTANT, where the downstream "
        "value is a literal with no source column.",
    )
    downstream: DatasetFieldRef
    operation: str | None = Field(
        default=None, description="Free-text transform description, e.g. IDENTITY, CONSTANT."
    )
    confidence: float | None = 1.0


class UpstreamEntryDoc(BaseModel):
    dataset: DatasetRef


class UpstreamLineageDoc(BaseModel):
    """Table-level and (optionally) column-level lineage for a dataset."""

    upstreams: list[UpstreamEntryDoc] = Field(
        default_factory=list, description="Upstream (source) datasets."
    )
    fineGrainedLineages: list[FineGrainedLineageDoc] | None = Field(
        default=None, description="Column-level lineage edges."
    )


class LinkDoc(BaseModel):
    """A link surfaced in DataHub's "Links" panel (the `institutionalMemory` aspect)."""

    url: str
    description: str | None = None


class DeprecationDoc(BaseModel):
    """Marks an entity deprecated. Emits the `deprecation` aspect."""

    deprecated: bool = Field(
        default=True, description="Set to false to explicitly un-deprecate an entity."
    )
    note: str | None = None
    decommissionTime: int | None = Field(
        default=None, description="Planned removal time, epoch millis."
    )
    actor: str | None = Field(
        default=None, description="Owner name; converted to a corpuser URN if not already one."
    )


# --- Cross-cutting aspect mixins --------------------------------------------
#
# Every entity `kind:` inherits exactly the mixins below that DataHub's entity
# registry (metadata-models/src/main/resources/entity-registry.yml, verified
# cell-by-cell against v1.7.0rc1-111-gb9890a0912) actually permits for that
# entity type. This makes per-kind validity static: a field that isn't valid
# on a kind simply isn't a field on that Pydantic model, rather than being a
# separate allowlist that has to be kept in sync with the class declarations.
# See docs/specs/entity-aspect-coverage-gaps.md and _PLANNING.md.
#
# Verified matrix (Y = mixin included, blank/'-' = not permitted on that kind):
#
#                  owners tags terms domain apps links deprecation structProps subTypes
#   DATASET          Y     Y    Y     Y      Y     Y      Y            Y          Y
#   CHART            Y     Y    Y     Y      Y     Y      Y            Y          Y
#   DASHBOARD        Y     Y    Y     Y      Y     Y      Y            Y          Y
#   QUERY            -     -    -     -      -     -      -            -          Y
#   INCIDENT         -     Y    -     -      -     -      -            -          -
#   DOCUMENT         Y     Y    Y     Y      -     Y      -            Y          Y
#   MLMODEL          Y     Y    Y     Y      Y     Y      Y            Y          Y
#   MLMODEL_GROUP    Y     Y    Y     Y      Y     Y      Y            Y          Y
#   MLFEATURE_TABLE  Y     Y    Y     Y      Y     Y      Y            Y          Y
#   MLFEATURE        Y     Y    Y     Y      Y     Y      Y            Y          Y
#   MLPRIMARY_KEY    Y     Y    Y     Y      Y     Y      Y            Y          Y
#   SEMANTIC_MODEL   Y     Y    Y     Y      Y     Y      Y            Y          Y
#   METRIC           Y     Y    Y     Y      Y     Y      Y            Y          Y
#   REPOSITORY       Y     Y    Y     Y      -     Y      -            Y          Y
#   API              Y     Y    Y     Y      -     Y      -            Y          Y
#   AGENT_SKILL      Y     Y    Y     Y      -     Y      -            Y          -
#   AI_AGENT         Y     Y    Y     Y      -     Y      -            Y          -
#   SERVICE          Y     Y    -     -      -     -      -            -          Y
#   CONTAINER        Y     Y    Y     Y      Y     Y      Y            Y          Y
#   DATA_FLOW        Y     Y    Y     Y      Y     Y      Y            Y          Y
#   DATA_JOB         Y     Y    Y     Y      Y     Y      Y            Y          (via `type`, see DataJobDoc)  # noqa: E501
#   DATA_PRODUCT     Y     Y    Y     Y      Y     Y      Y            Y          Y
#   DOMAIN           Y     -    -     -      -     Y      Y            Y          -
#   APPLICATION      Y     Y    -     Y      -     Y      -            Y          Y
#   GLOSSARY_TERM    Y     Y    -     Y      Y     Y      Y            Y          Y
#   GLOSSARY_NODE    Y     Y    -     Y      -     Y      -            Y          Y
#   TAG              Y     -    -     -      -     -      Y            -          -
#   ASSERTION        Y     Y    -     -      -     -      -            -          -


class _AllowExtraFields(BaseModel):
    """Base for every kind-discriminated entity document.

    `extra="allow"` so a typo'd or unsupported field doesn't hard-fail parsing
    -- kept consistent with the connector's warn-and-skip philosophy. After
    validation, `input_contract` finds the unknown fields, at any depth, and the
    loader reports them as a warning (escalated to an error under
    `fail_on_unresolved_reference`), so authors are never *silently* ignored.
    """

    model_config = ConfigDict(extra="allow")


class HasOwners(BaseModel):
    owners: OwnersField | None = None


class HasTags(BaseModel):
    tags: StringList | None = None


class HasTerms(BaseModel):
    glossaryTerms: StringList | None = None


class HasDomain(BaseModel):
    domains: str | None = None


class HasApplications(BaseModel):
    applications: StringList | None = Field(
        default=None, description="ids of the APPLICATION documents this entity belongs to."
    )


class HasLinks(BaseModel):
    links: list[LinkDoc] | None = Field(
        default=None,
        description="Links shown in DataHub's 'Links' panel (the institutionalMemory aspect).",
    )


class HasDeprecation(BaseModel):
    deprecation: DeprecationDoc | None = None


class HasStructuredProps(BaseModel):
    structuredProperties: dict[str, Any] | None = Field(
        default=None,
        description="Map of structuredProperty qualifiedName -> value (or list of values).",
    )


class HasSubTypes(BaseModel):
    subTypes: SubTypesField | None = None


class SchemaFieldDoc(HasTags, HasTerms, HasStructuredProps, HasDeprecation, BaseModel):
    """A single column/field in a dataset's schema.

    Cross-cutting mixins per `schemaField`'s entry in entity-registry.yml:
    tags/glossaryTerms/structuredProperties/deprecation are permitted (as
    are ownership/domains/subTypes/documentation/businessAttributes, not
    exposed here -- no current use case, see _PLANNING.md Phase 3 scope).
    """

    fieldPath: str
    type: str = Field(
        description=f"{_COLUMN_TYPE} Put the source system's own type in 'nativeDataType'."
    )
    description: str | None = None
    nativeDataType: str | None = Field(
        default=None, description="The source system's own type name, e.g. VARCHAR(255)."
    )
    partOfKey: bool = False
    nullable: bool | None = None
    logicalParent: str | None = Field(
        default=None,
        description="fieldPath of the column this one is a physical instance of, on the "
        "dataset's own `logicalParent`. Requires `logicalParent` on the dataset. Several "
        "columns may name the same logical column. DataHub checks both columns against "
        "the schemas it has already written, so every logicalParent is emitted last and, "
        "with an asynchronous sink (the default `ASYNC_BATCH`, `ASYNC`, `datahub-kafka`), "
        "after a Commit wait (`commit_wait_seconds`). With no wait (no graph, or "
        "the option at 0), the run reports a warning recommending `mode: SYNC`, or fails "
        "under `strict_version` (a dry run only warns).",
    )


class SchemaBlock(BaseModel):
    """A dataset's full schema: its fields and any foreign keys."""

    fields: list[SchemaFieldDoc] = Field(default_factory=list)
    foreignKeys: list[ForeignKeyDoc] | None = None


class DisplayPropertiesDoc(BaseModel):
    """Colour surfaced in the DataHub UI. Emits the `displayProperties` aspect.
    (`icon` is not supported yet -- DataHub's `IconPropertiesClass` needs an
    icon library/name/style triple with no natural single-field shorthand.)"""

    colorHex: str | None = None


class DataPlatformDoc(_AllowExtraFields):
    """Registers a custom data platform (e.g. one not built into DataHub's
    core platform list). Not needed for well-known platforms like `postgres`
    or `duckdb` -- only for platforms DataHub doesn't already know about."""

    kind: Literal["DATA_PLATFORM"]
    name: str = Field(
        description="Platform identifier, e.g. 'pathling'. Becomes urn:li:dataPlatform:<name>."
    )
    displayName: str | None = None
    type: Literal[
        "FILE_SYSTEM",
        "KEY_VALUE_STORE",
        "MESSAGE_BROKER",
        "OBJECT_STORE",
        "OLAP_DATASTORE",
        "OTHERS",
        "QUERY_ENGINE",
        "RELATIONAL_DB",
        "SEARCH_ENGINE",
    ] = "OTHERS"
    logoUrl: str | None = None
    datasetNameDelimiter: str = "."


class TagDoc(HasOwners, HasDeprecation, _AllowExtraFields):
    """A tag definition. Referenced elsewhere via `tags: [<name>]`."""

    kind: Literal["TAG"]
    name: str
    description: str | None = None
    colorHex: str | None = None


class GlossaryNodeDoc(
    HasOwners, HasTags, HasDomain, HasLinks, HasStructuredProps, HasSubTypes, _AllowExtraFields
):
    """A glossary category/folder that groups related glossary terms."""

    kind: Literal["GLOSSARY_NODE"]
    id: str = Field(
        description=(
            "Stable identifier, becomes urn:li:glossaryNode:<id>. Referenced via 'parentNode'."
        )
    )
    name: str
    definition: str | None = None
    parentNode: str | None = Field(
        default=None, description="id of a parent GLOSSARY_NODE, for nested categories."
    )
    displayProperties: DisplayPropertiesDoc | None = None


class GlossaryRelatedTermsDoc(BaseModel):
    """Relationships to other glossary terms. Emits the `glossaryRelatedTerms`
    aspect. Each list holds ids of other GLOSSARY_TERM documents."""

    isRelatedTerms: StringList | None = Field(
        default=None,
        description="'is a' relationships, e.g. this term is a kind of the related term.",
    )
    hasRelatedTerms: StringList | None = Field(
        default=None,
        description="'has a' relationships, e.g. this term has the related term as a part.",
    )
    values: StringList | None = Field(
        default=None, description="Related terms representing possible values of this term."
    )
    relatedTerms: StringList | None = Field(
        default=None, description="General 'is related to' relationships."
    )


class GlossaryTermDoc(
    HasOwners,
    HasTags,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A glossary term. Referenced elsewhere via `glossaryTerms: [<id>]`."""

    kind: Literal["GLOSSARY_TERM"]
    id: str = Field(description="Stable identifier, becomes urn:li:glossaryTerm:<id>.")
    name: str
    definition: str | None = None
    parentNode: str | None = Field(
        default=None, description="id of the GLOSSARY_NODE this term belongs to."
    )
    glossaryRelatedTerms: GlossaryRelatedTermsDoc | None = None
    termSource: str | None = Field(default=None, description="e.g. 'EXTERNAL' or 'INTERNAL'.")
    sourceRef: str | None = Field(
        default=None,
        description="Name of the external source this term came from, if termSource is EXTERNAL.",
    )
    sourceUrl: str | None = None
    displayProperties: DisplayPropertiesDoc | None = None


class AllowedValueDoc(BaseModel):
    value: Any = Field(
        description="Of the type of the property: a number without quotes for `number`, text for "
        "the others. Quote a text that YAML would read as a number or a boolean. A date without "
        "a time needs no quotes. For `date`, a day written YYYY-MM-DD, from 1000-01-01."
    )
    description: str | None = None


class StructuredPropertySettingsDoc(BaseModel):
    showInAssetSummary: bool | None = None
    showInSearchFilters: bool | None = None
    showInColumnsTable: bool | None = None
    showAsAssetBadge: bool | None = None
    isHidden: bool | None = None


_VERSION_DIGITS = 14
_VERSION_PATTERN = f"[0-9]{{{_VERSION_DIGITS}}}"


def _version_as_text(value: Any) -> str:  # noqa: ANN401 -- a raw YAML value, as `_coerce_to_list`
    """A version without quotes is a number for YAML. An empty one is refused: it would remove
    the version without a word."""
    # A larger number may be too long for Python to write.
    if isinstance(value, int) and not isinstance(value, bool) and value < 10**_VERSION_DIGITS:
        value = str(value)
    if not isinstance(value, str) or not re.fullmatch(_VERSION_PATTERN, value):
        raise ValueError(f"must be exactly {_VERSION_DIGITS} digits, such as 20261231000000")
    return value


# None only if the field isn't there. The servers accept no other form than these digits, and
# compare versions as text.
DefinitionVersion = Annotated[
    str | None,
    BeforeValidator(_version_as_text),
    WithJsonSchema(
        {
            "anyOf": [
                {"type": "string", "pattern": f"^{_VERSION_PATTERN}$"},
                {
                    "type": "integer",
                    "minimum": 10 ** (_VERSION_DIGITS - 1),
                    "maximum": 10**_VERSION_DIGITS - 1,
                },
            ]
        }
    ),
]


class StructuredPropertyDoc(_AllowExtraFields):
    """A custom structured property definition (a typed, filterable field
    attachable to datasets/data products/etc, beyond built-in DataHub fields).
    """

    kind: Literal["STRUCTURED_PROPERTY"]
    qualifiedName: str = Field(
        description="Globally unique dotted name, e.g. 'org.example.legalBasis'."
    )
    displayName: str | None = None
    description: str | None = None
    cardinality: Literal["SINGLE", "MULTIPLE"] = Field(
        default="SINGLE", description="How many values an entity may have."
    )
    valueType: Literal["string", "rich_text", "number", "date", "urn"]
    allowedValues: list[AllowedValueDoc] | None = Field(
        default=None,
        description="Restrict to an enum of allowed values; omit to allow any value. DataHub "
        "refuses to remove one that it already has, or to add a first one, without a new "
        "`version`.",
    )
    version: DefinitionVersion = Field(
        default=None,
        description="Exactly 14 digits, e.g. 20261231000000, higher than the last one. Only for a "
        "change that DataHub refuses otherwise: fewer allowed values, another valueType, or "
        "MULTIPLE to SINGLE. It takes the values that entities already have out of search, until "
        "a reindex. Never remove it.",
    )
    entityTypes: list[str] = Field(
        default_factory=list,
        description=(
            "Which entity types this property can be attached to, e.g. [dataset, dataProduct]."
        ),
    )
    typeQualifier: list[str] | None = Field(
        default=None,
        description="For valueType 'urn': list of allowed target entity-type URNs "
        "(e.g. 'urn:li:entityType:datahub.dataProduct'). Maps to the 'allowedTypes' qualifier.",
    )
    settings: StructuredPropertySettingsDoc | None = Field(
        default=None, description="Where this property is surfaced in the DataHub UI."
    )


class DomainDoc(HasOwners, HasLinks, HasDeprecation, HasStructuredProps, _AllowExtraFields):
    """A business domain, used to group related datasets/data products.
    Referenced elsewhere via `domains: <id>`."""

    kind: Literal["DOMAIN"]
    id: str = Field(description="Stable identifier, becomes urn:li:domain:<id>.")
    name: str
    description: str | None = None
    parentDomain: str | None = Field(
        default=None, description="id of a parent DOMAIN, for nested domain trees."
    )
    displayProperties: DisplayPropertiesDoc | None = None


class ApplicationLineageEdgeDoc(BaseModel):
    """One edge in an APPLICATION's `applicationLineage`. Exactly one of `api`
    or `dataset` must be set -- `applicationLineage`'s underlying edges accept
    either an `api` or a `dataset` entity, never both."""

    api: str | None = Field(default=None, description="id of an API document.")
    dataset: DatasetRef | None = None


class ApplicationLineageDoc(BaseModel):
    """Which APIs/datasets an APPLICATION consumes and produces."""

    consumes: list[ApplicationLineageEdgeDoc] | None = Field(
        default=None, description="Upstream APIs/datasets this application reads from."
    )
    produces: list[ApplicationLineageEdgeDoc] | None = Field(
        default=None, description="Downstream APIs/datasets this application writes to."
    )


class ApplicationDoc(
    HasOwners, HasTags, HasDomain, HasLinks, HasStructuredProps, HasSubTypes, _AllowExtraFields
):
    """A source application/system (e.g. an EHR, an ERP). Referenced elsewhere
    via `applications: [<id>]`."""

    kind: Literal["APPLICATION"]
    id: str = Field(description="Stable identifier, becomes urn:li:application:<id>.")
    name: str
    description: str | None = None
    applicationLineage: ApplicationLineageDoc | None = Field(
        default=None, description="APIs/datasets this application consumes and produces."
    )


class ContainerDoc(
    ContainerRef,
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A container (database, schema, bucket, ...). Emitted with parents
    before children automatically, regardless of declaration order across
    files. See `ContainerRef` for how the URN is computed."""

    kind: Literal["CONTAINER"]
    name: str
    description: str | None = None
    externalUrl: str | None = None
    parentContainer: ContainerRef | None = Field(
        default=None,
        description="Reference to the parent container, if any (e.g. a schema's parent database).",
    )
    properties: dict[str, Any] | None = None


class DatasetDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A dataset (table, view, topic, file, ...)."""

    model_config = ConfigDict(populate_by_name=True)

    kind: Literal["DATASET"]
    name: str
    platform: str
    env: Env = "PROD"
    instance: str | None = None
    displayName: str | None = None
    description: str | None = None
    container: ContainerRef | None = Field(
        default=None, description="The dataset's parent container."
    )
    schema_block: SchemaBlock | None = Field(default=None, alias="schema")
    properties: dict[str, Any] | None = None
    externalUrl: str | None = None
    upstreamLineage: UpstreamLineageDoc | None = None
    viewProperties: ViewPropertiesDoc | None = Field(
        default=None,
        description="For views: the view's SQL definition. Set subTypes: View alongside it. "
        "No lineage is inferred from viewLogic -- declare upstreamLineage explicitly if needed.",
    )
    logicalParent: DatasetRef | None = Field(
        default=None,
        description="The logical model (a dataset, usually on the `logical` platform) this "
        "dataset is a physical instance of. Emits the logicalParent aspect. Map individual "
        "columns with `logicalParent` on `schema.fields[]`.",
    )


class ChartRef(BaseModel):
    """Reference to a CHART by its natural (platform, instance, name) key."""

    platform: str
    name: str
    instance: str | None = Field(
        default=None,
        description="Platform instance the chart declares, if any. Part of its URN.",
    )


class DashboardRef(BaseModel):
    """Reference to a DASHBOARD by its natural (platform, instance, name) key."""

    platform: str
    name: str
    instance: str | None = Field(
        default=None,
        description="Platform instance the dashboard declares, if any. Part of its URN.",
    )


class ChartDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A chart/visualization from a BI tool (Superset, Looker, Tableau, ...).
    Referenced from a DASHBOARD's `charts:` field by (platform, instance, name)."""

    kind: Literal["CHART"]
    name: str = Field(
        description="Chart identifier within its platform. Becomes part of the chart URN."
    )
    platform: str = Field(description="The BI tool, e.g. 'superset', 'looker', 'tableau'.")
    instance: str | None = None
    displayName: str | None = None
    description: str | None = None
    chartUrl: str | None = Field(
        default=None, description="Link to the chart in its native BI tool."
    )
    chartType: (
        Literal[
            "BAR",
            "PIE",
            "SCATTER",
            "TABLE",
            "TEXT",
            "LINE",
            "AREA",
            "HISTOGRAM",
            "BOX_PLOT",
            "WORD_CLOUD",
            "COHORT",
        ]
        | None
    ) = None
    externalUrl: str | None = None
    container: ContainerRef | None = Field(
        default=None, description="The chart's parent container, if any."
    )
    inputDatasets: list[DatasetRef] | None = Field(
        default=None, description="Datasets this chart is built from."
    )
    properties: dict[str, Any] | None = None


class DashboardDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A dashboard: a collection of charts (and/or nested dashboards) from a
    BI tool (Superset, Looker, Tableau, ...)."""

    kind: Literal["DASHBOARD"]
    name: str = Field(
        description="Dashboard identifier within its platform. Becomes part of the dashboard URN."
    )
    platform: str = Field(description="The BI tool, e.g. 'superset', 'looker', 'tableau'.")
    instance: str | None = None
    displayName: str | None = None
    description: str | None = None
    dashboardUrl: str | None = Field(
        default=None, description="Link to the dashboard in its native BI tool."
    )
    externalUrl: str | None = None
    container: ContainerRef | None = Field(
        default=None, description="The dashboard's parent container, if any."
    )
    charts: list[ChartRef] | None = Field(
        default=None, description="Charts shown on this dashboard."
    )
    dashboards: list[DashboardRef] | None = Field(
        default=None, description="Other dashboards nested under this one."
    )
    inputDatasets: list[DatasetRef] | None = Field(
        default=None, description="Datasets this dashboard is built from."
    )
    properties: dict[str, Any] | None = None


class QuerySubjectRef(DatasetRef):
    """A dataset (or, with `fieldPath`, one of its columns) that a QUERY reads."""

    fieldPath: str | None = None


class QueryDoc(HasSubTypes, _AllowExtraFields):
    """A saved/observed query (e.g. the SQL behind a dashboard or a dbt model).
    `query` only permits `subTypes` among the cross-cutting aspects."""

    kind: Literal["QUERY"]
    id: str = Field(description="Stable identifier, becomes urn:li:query:<id>.")
    name: str | None = None
    description: str | None = None
    statement: str = Field(description="The query text, e.g. a SQL SELECT statement.")
    language: Literal["SQL", "UNKNOWN"] = "SQL"
    source: Literal["MANUAL", "SYSTEM"] = Field(
        default="MANUAL", description="MANUAL (hand-authored here) or SYSTEM (observed)."
    )
    subjects: list[QuerySubjectRef] | None = Field(
        default=None, description="Datasets/columns this query reads."
    )


class IncidentStatusDoc(BaseModel):
    state: Literal["ACTIVE", "RESOLVED"] = "ACTIVE"
    stage: (
        Literal["TRIAGE", "INVESTIGATION", "WORK_IN_PROGRESS", "FIXED", "NO_ACTION_REQUIRED"] | None
    ) = None
    message: str | None = None


class IncidentSourceDoc(BaseModel):
    type: Literal["MANUAL", "ASSERTION_FAILURE"]
    sourceUrn: str | None = Field(
        default=None,
        description=(
            "Full URN of the triggering entity, e.g. an ASSERTION's urn, "
            "if type is ASSERTION_FAILURE."
        ),
    )


class IncidentDoc(HasTags, _AllowExtraFields):
    """A data quality/operational incident. `incident` only permits `tags`
    among the cross-cutting aspects."""

    kind: Literal["INCIDENT"]
    id: str = Field(description="Stable identifier, becomes urn:li:incident:<id>.")
    type: Literal["OPERATIONAL", "FRESHNESS", "VOLUME", "SQL", "FIELD", "DATA_SCHEMA", "CUSTOM"]
    customType: str | None = Field(
        default=None, description="Free-text type name, required if type is CUSTOM."
    )
    title: str | None = None
    description: str | None = None
    priority: int | None = None
    entities: list[str] = Field(
        description="Full URNs of the entities (usually datasets) affected."
    )
    status: IncidentStatusDoc | None = None
    assignees: StringList | None = Field(
        default=None, description="Owner names; converted to corpuser URNs if not already URNs."
    )
    source: IncidentSourceDoc | None = None
    startedAt: int | None = Field(default=None, description="Epoch millis.")
    notes: StringList | None = Field(
        default=None, description="Free-text notes about this incident."
    )


class DocumentDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasLinks,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A knowledge-base document (a runbook, a FAQ, an AI-context note, ...).
    `document` permits owners/tags/glossaryTerms/domains/links/
    structuredProperties/subTypes, but not applications or deprecation."""

    kind: Literal["DOCUMENT"]
    id: str = Field(description="Stable identifier, becomes urn:li:document:<id>.")
    title: str
    text: str | None = Field(
        default=None,
        description=(
            "Markdown body, stored natively in DataHub. Required unless externalUrl is set."
        ),
    )
    status: Literal["PUBLISHED", "UNPUBLISHED"] = "PUBLISHED"
    showInGlobalContext: bool = Field(
        default=True,
        description=(
            "If false, only reachable via relatedAssets/relatedDocuments "
            "-- useful for AI-only context documents."
        ),
    )
    platform: str | None = Field(
        default=None,
        description=(
            "The external system's platform, e.g. 'confluence'. Required if externalUrl is set."
        ),
    )
    externalUrl: str | None = Field(
        default=None, description="Link to the document in an external system."
    )
    externalId: str | None = None
    parentDocument: str | None = Field(
        default=None, description="id of a parent DOCUMENT, for hierarchical organization."
    )
    relatedAssets: list[str] | None = Field(
        default=None, description="Full URNs of related data assets (datasets, dashboards, ...)."
    )
    relatedDocuments: StringList | None = Field(
        default=None, description="ids of related DOCUMENT documents."
    )
    properties: dict[str, Any] | None = None


class MLFeatureRef(BaseModel):
    """Reference to an MLFEATURE by its natural (featureNamespace, name) key."""

    featureNamespace: str
    name: str


class MLPrimaryKeyRef(BaseModel):
    """Reference to an MLPRIMARY_KEY by its natural (featureNamespace, name) key."""

    featureNamespace: str
    name: str


class MLModelGroupRef(BaseModel):
    """Reference to an MLMODEL_GROUP by its natural (platform, name, env) key."""

    platform: str
    name: str
    env: Env = "PROD"
    instance: str | None = None


class MLFeatureTableDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A feature store's feature table (e.g. a Feast feature view)."""

    kind: Literal["MLFEATURE_TABLE"]
    name: str = Field(
        description="Feature table identifier. Becomes part of the mlFeatureTable URN."
    )
    platform: str = Field(description="The feature store platform, e.g. 'feast'.")
    description: str | None = None
    properties: dict[str, Any] | None = None
    mlFeatures: list[MLFeatureRef] | None = Field(
        default=None, description="Features in this table."
    )
    mlPrimaryKeys: list[MLPrimaryKeyRef] | None = Field(
        default=None, description="Primary key(s) of this table."
    )


class MLFeatureDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A single feature in a feature store."""

    kind: Literal["MLFEATURE"]
    featureNamespace: str = Field(
        description="The feature's namespace, usually its feature table's name."
    )
    name: str
    description: str | None = None
    dataType: MLFeatureDataType | None = None
    properties: dict[str, Any] | None = None
    sources: list[QuerySubjectRef] | None = Field(
        default=None,
        description="Dataset(s) this feature is derived from. DataHub links ML "
        "features to whole datasets only: a 'fieldPath' is dropped, with a warning.",
    )


class MLPrimaryKeyDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A feature table's primary key."""

    kind: Literal["MLPRIMARY_KEY"]
    featureNamespace: str
    name: str
    description: str | None = None
    dataType: MLFeatureDataType | None = None
    properties: dict[str, Any] | None = None
    sources: list[QuerySubjectRef] = Field(
        description="Dataset(s) this primary key is derived from. DataHub links ML "
        "primary keys to whole datasets only: a 'fieldPath' is dropped, with a warning."
    )


class MLModelGroupDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A group of related ML model versions (e.g. all versions of one MLflow registered model)."""

    kind: Literal["MLMODEL_GROUP"]
    name: str = Field(description="Model group identifier. Becomes part of the mlModelGroup URN.")
    platform: str
    instance: str | None = None
    env: Env = "PROD"
    displayName: str | None = None
    description: str | None = None
    externalUrl: str | None = None
    properties: dict[str, Any] | None = None
    container: ContainerRef | None = Field(
        default=None, description="The model group's parent container, if any."
    )


class IntendedUseDoc(BaseModel):
    """[MLMODEL model card] Intended and out-of-scope uses. Emits the `intendedUse` aspect."""

    primaryUses: list[str] | None = None
    primaryUsers: list[str] | None = None
    outOfScopeUses: list[str] | None = None


class CaveatDetailsDoc(BaseModel):
    needsFurtherTesting: bool | None = None
    caveatDescription: str | None = None
    groupsNotRepresented: list[str] | None = None


class EthicalConsiderationsDoc(BaseModel):
    """[MLMODEL model card] Emits the `mlModelEthicalConsiderations` aspect."""

    data: list[str] | None = None
    humanLife: list[str] | None = None
    mitigations: list[str] | None = None
    risksAndHarms: list[str] | None = None
    useCases: list[str] | None = None


class CaveatsAndRecommendationsDoc(BaseModel):
    """[MLMODEL model card] Emits the `mlModelCaveatsAndRecommendations` aspect."""

    caveats: CaveatDetailsDoc | None = None
    recommendations: str | None = None
    idealDatasetCharacteristics: list[str] | None = None


class MLModelDataDoc(BaseModel):
    """[MLMODEL model card] One dataset used for training or evaluation -- an entry of
    the `mlModelTrainingData`/`mlModelEvaluationData` aspects."""

    dataset: DatasetRef
    motivation: str | None = None
    preProcessing: list[str] | None = None


class MLModelFactorDoc(BaseModel):
    groups: list[str] | None = None
    instrumentation: list[str] | None = None
    environment: list[str] | None = None


class MLModelFactorPromptsDoc(BaseModel):
    """[MLMODEL model card] Emits the `mlModelFactorPrompts` aspect."""

    relevantFactors: list[MLModelFactorDoc] | None = None
    evaluationFactors: list[MLModelFactorDoc] | None = None


class MLModelMetricsDoc(BaseModel):
    """[MLMODEL model card] Emits the `mlModelMetrics` aspect."""

    performanceMeasures: list[str] | None = None
    decisionThreshold: list[str] | None = None


class MLModelSourceCodeDoc(BaseModel):
    type: Literal[
        "TRAINING_PIPELINE_SOURCE_CODE", "EVALUATION_PIPELINE_SOURCE_CODE", "ML_MODEL_SOURCE_CODE"
    ]
    sourceCodeUrl: str


class MLModelDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """An ML model version. Its full "model card" is supported: intended use, ethical
    considerations, caveats/recommendations, training/evaluation data, factor prompts,
    metrics, and source code -- all valid only on `mlModel` per the entity registry, so
    they live directly on this model rather than as a shared mixin (D1 is for aspects
    shared *across* kinds). `cost` is deliberately not exposed -- a financial
    discriminated-union structure outside the usual "model card" concept, with no
    current use case."""

    kind: Literal["MLMODEL"]
    name: str = Field(description="Model version identifier. Becomes part of the mlModel URN.")
    platform: str
    instance: str | None = None
    env: Env = "PROD"
    displayName: str | None = None
    description: str | None = None
    type: str | None = Field(
        default=None, description="Free-text model type, e.g. 'classification'."
    )
    externalUrl: str | None = None
    properties: dict[str, Any] | None = None
    hyperParameters: dict[str, Any] | None = None
    modelGroup: MLModelGroupRef | None = Field(
        default=None, description="The MLMODEL_GROUP this version belongs to."
    )
    mlFeatures: list[MLFeatureRef] | None = Field(
        default=None, description="Features this model consumes."
    )
    container: ContainerRef | None = Field(
        default=None, description="The model's parent container, if any."
    )
    intendedUse: IntendedUseDoc | None = None
    ethicalConsiderations: EthicalConsiderationsDoc | None = None
    caveatsAndRecommendations: CaveatsAndRecommendationsDoc | None = None
    trainingData: list[MLModelDataDoc] | None = None
    evaluationData: list[MLModelDataDoc] | None = None
    factorPrompts: MLModelFactorPromptsDoc | None = None
    metrics: MLModelMetricsDoc | None = None
    sourceCode: list[MLModelSourceCodeDoc] | None = None


class AiContextDoc(BaseModel):
    """Freeform AI-consumption hints (synonyms, instructions, examples). Emits the
    `aiContext` aspect. Valid on SEMANTIC_MODEL and METRIC."""

    synonyms: list[str] | None = None
    instructions: str | None = None
    examples: list[str] | None = None
    customInstructions: str | None = None


class SemanticModelRef(BaseModel):
    """Reference to a SEMANTIC_MODEL by its natural (platform, path, id) key."""

    platform: str
    path: str
    id: str


class SemanticFieldSpecDoc(BaseModel):
    """One field of a SEMANTIC_MODEL logical dataset (see `SemanticModelDatasetDoc`).

    Maps to the SDK's `SemanticFieldInput`; emits a `semanticFieldAnnotation` aspect on
    the field. Unlike `SchemaFieldDoc` (a physical column) this carries semantic-layer
    intent: whether the field is a dimension, a measure, a filter, or plain metadata.
    """

    fieldPath: str
    type: str = Field(
        default="string", description="Native type name, e.g. 'VARCHAR(255)', 'BIGINT'."
    )
    semanticType: Literal["DIMENSION", "MEASURE", "FILTER", "OTHER"] = Field(
        default="OTHER", description="The field's role in the semantic model."
    )
    description: str | None = None
    nullable: bool = True
    partOfKey: bool = False
    expression: str | None = Field(
        default=None, description="SQL expression for a derived field or measure."
    )
    aggregationFunction: str | None = Field(
        default=None, description="e.g. 'sum', 'count_distinct'. Only meaningful for a MEASURE."
    )
    isTimeDimension: bool = False


class SemanticModelDatasetDoc(_AllowExtraFields):
    """A *logical* dataset a SEMANTIC_MODEL exposes: an aliased, schema-bearing view,
    distinct from any physical source table.

    Emits onto its own dataset URN -- platform = the model's platform, name defaults to
    ``<model path>/<model id>.<alias>`` -- so it never collides with a physical DATASET
    document. `sourceDatasets` records the physical lineage. See _PLANNING.md, Phase 5B.
    """

    alias: str = Field(description="Alias used to reference this dataset in metric expressions.")
    name: str | None = Field(
        default=None,
        description="Logical dataset name; defaults to '<model path>/<model id>.<alias>'.",
    )
    env: Env = "PROD"
    description: str | None = None
    viewDefinition: str | None = Field(
        default=None, description="The view's native SQL/definition."
    )
    fields: list[SemanticFieldSpecDoc] = Field(default_factory=list, alias="schema")
    sourceDatasets: list[DatasetRef] | None = Field(
        default=None, description="Physical dataset(s) this logical dataset is derived from."
    )


class MetricRef(BaseModel):
    """Reference to a METRIC by its natural (platform, path, id) key."""

    platform: str
    path: str
    id: str


class SemanticModelDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A semantic-layer model (e.g. a dbt semantic model / Looker explore) -- the entity a
    METRIC is defined against.

    `datasets` are the model's *logical* datasets (aliased, schema-bearing views), authored
    inline via `SemanticModelDatasetDoc` -- the SDK stopped accepting bare dataset URNs for
    membership in acryl-datahub 1.7.0.5 (see _PLANNING.md, Phase 5B). `relationships`
    (aliased cross-dataset joins) and `semanticContent` (vector embeddings) remain out of
    scope: the latter is system-computed, the former is a follow-up on top of the aliased
    datasets now modelled here."""

    kind: Literal["SEMANTIC_MODEL"]
    platform: str = Field(description="e.g. 'dbt', 'looker'.")
    path: str = Field(description="Logical path/folder. Part of the semanticModel URN.")
    id: str = Field(description="Identifier. Part of the semanticModel URN.")
    instance: str | None = None
    displayName: str | None = None
    description: str | None = None
    externalUrl: str | None = None
    nativeDefinition: str | None = Field(
        default=None, description="The model's native source definition, e.g. its dbt YAML/SQL."
    )
    datasets: list[SemanticModelDatasetDoc] | None = Field(
        default=None,
        description="Logical datasets this semantic model exposes (aliased, schema-bearing).",
    )
    aiContext: AiContextDoc | None = None


class MetricDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A business metric definition (e.g. a dbt metric), always scoped to a
    SEMANTIC_MODEL."""

    kind: Literal["METRIC"]
    platform: str
    path: str = Field(description="Logical path/folder. Part of the metric URN.")
    id: str = Field(description="Identifier. Part of the metric URN.")
    instance: str | None = None
    semanticModel: SemanticModelRef = Field(
        description="The SEMANTIC_MODEL this metric is defined against."
    )
    displayName: str | None = None
    description: str | None = None
    externalUrl: str | None = None
    expression: str | None = Field(
        default=None, description="The metric's SQL expression, e.g. 'count(x) / count(*)'."
    )
    derivedFrom: list[MetricRef] | None = Field(
        default=None, description="Other metrics this one is computed from."
    )
    relatedMetrics: list[MetricRef] | None = Field(
        default=None, description="Loosely related metrics."
    )
    datasetUpstreams: list[DatasetRef] | None = Field(
        default=None, description="Datasets this metric reads from directly."
    )
    aiContext: AiContextDoc | None = None


class MLModelRef(BaseModel):
    """Reference to an MLMODEL by its natural (platform, name, env) key."""

    platform: str
    name: str
    env: Env = "PROD"
    instance: str | None = None


class McpServerDoc(BaseModel):
    """If a SERVICE is itself an MCP server -- emits the mcpServerProperties aspect."""

    url: str
    transport: Literal["HTTP", "SSE", "WEBSOCKET"] | None = None
    timeout: float | None = None
    customHeaders: dict[str, str] | None = None


class ServiceDefinitionDoc(BaseModel):
    """A service's machine-readable interface definition (e.g. an OpenAPI document),
    emits the serviceDefinition aspect."""

    format: Literal["OPENAPI", "GRAPHQL_SDL", "GRPC_PROTO", "ASYNCAPI", "JSON_SCHEMA", "OTHER"]
    rawSpec: str = Field(description="The raw definition text, e.g. an OpenAPI YAML document.")
    version: str | None = None
    externalUrl: str | None = None


class RestApiDoc(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"]
    path: str


class ApiSignatureDoc(BaseModel):
    """Only `schemaDefinition` (free text) is exposed -- structured input/output field
    lists are out of scope. See _PLANNING.md, Phase 5C."""

    schemaDefinition: str | None = None


class RepositorySourceDoc(BaseModel):
    externalUrl: str | None = None
    externalId: str | None = None


class SkillSourceRepositoryDoc(BaseModel):
    repositoryUrn: str | None = Field(
        default=None, description="id of a REPOSITORY document; converted to a repository URN."
    )
    url: str | None = None
    path: str | None = None


class AIAgentSourceDoc(BaseModel):
    type: Literal["SYSTEM", "NATIVE", "EXTERNAL"]
    clonedFrom: str | None = Field(
        default=None, description="id of another AI_AGENT this one was cloned from."
    )


class AIAgentDependenciesDoc(BaseModel):
    skills: StringList | None = Field(default=None, description="ids of AGENT_SKILL documents.")
    tools: StringList | None = Field(
        default=None, description="ids of API documents this agent invokes as tools."
    )
    models: list[MLModelRef] | None = Field(
        default=None, description="MLMODEL entities this agent relies on."
    )


class RepositoryDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasLinks,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A source code repository (e.g. a GitLab/GitHub project). `repository`
    permits owners/tags/glossaryTerms/domains/links/structuredProperties/subTypes,
    but not applications or deprecation."""

    kind: Literal["REPOSITORY"]
    id: str = Field(description="Stable identifier, becomes urn:li:repository:<id>.")
    name: str
    description: str | None = None
    platform: str | None = Field(
        default=None,
        description="e.g. 'gitlab', 'github' -- emits the dataPlatformInstance aspect.",
    )
    instance: str | None = None
    defaultBranch: str | None = None
    languages: StringList | None = None
    license: str | None = None
    homepageUrl: str | None = None
    archived: bool | None = None
    source: RepositorySourceDoc | None = None
    forkOf: str | None = Field(
        default=None, description="id of another REPOSITORY this one was forked from."
    )


class ApiDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasLinks,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A callable API (e.g. a REST endpoint). `api` permits owners/tags/
    glossaryTerms/domains/links/structuredProperties/subTypes, but not
    applications or deprecation."""

    kind: Literal["API"]
    id: str = Field(description="Stable identifier, becomes urn:li:api:<id>.")
    name: str
    description: str | None = None
    externalUrl: str | None = None
    sourceRepository: str | None = Field(default=None, description="id of a REPOSITORY document.")
    restApi: RestApiDoc | None = None
    signature: ApiSignatureDoc | None = None
    platform: str | None = Field(
        default=None, description="e.g. 'kong' -- emits the dataPlatformInstance aspect."
    )
    instance: str | None = None


class AgentSkillDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasLinks,
    HasStructuredProps,
    _AllowExtraFields,
):
    """A reusable capability an AI_AGENT can invoke. `agentSkill` permits
    owners/tags/glossaryTerms/domains/links/structuredProperties, but not
    applications, deprecation, or subTypes."""

    kind: Literal["AGENT_SKILL"]
    id: str = Field(description="Stable identifier, becomes urn:li:agentSkill:<id>.")
    name: str
    description: str | None = None
    instructions: str | None = None
    requiredTools: StringList | None = Field(
        default=None, description="ids of API documents this skill requires."
    )
    sourceRepository: SkillSourceRepositoryDoc | None = None
    platform: str | None = Field(default=None, description="Emits the dataPlatformInstance aspect.")
    instance: str | None = None


class AIAgentDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasLinks,
    HasStructuredProps,
    _AllowExtraFields,
):
    """An AI agent. `aiAgent` permits owners/tags/glossaryTerms/domains/links/
    structuredProperties, but not applications, deprecation, or subTypes."""

    kind: Literal["AI_AGENT"]
    id: str = Field(description="Stable identifier, becomes urn:li:aiAgent:<id>.")
    name: str
    tagline: str | None = None
    description: str | None = None
    instructions: str | None = None
    source: AIAgentSourceDoc | None = None
    dependencies: AIAgentDependenciesDoc | None = None
    displayProperties: DisplayPropertiesDoc | None = None
    platform: str | None = Field(default=None, description="Emits the dataPlatformInstance aspect.")
    instance: str | None = None


class ServiceDoc(HasOwners, HasTags, HasSubTypes, _AllowExtraFields):
    """A running service (possibly an MCP server). `service` only permits
    owners/tags/subTypes among the cross-cutting aspects."""

    kind: Literal["SERVICE"]
    id: str = Field(description="Stable identifier, becomes urn:li:service:<id>.")
    displayName: str
    description: str | None = None
    lifecycle: Literal["EXPERIMENTAL", "PRODUCTION", "DEPRECATED"] | None = None
    apis: StringList | None = Field(
        default=None, description="ids of API documents this service exposes."
    )
    sourceRepository: str | None = Field(default=None, description="id of a REPOSITORY document.")
    mcpServer: McpServerDoc | None = None
    definition: ServiceDefinitionDoc | None = None
    properties: dict[str, Any] | None = Field(
        default=None,
        description="Not emitted yet: DataHub 1.7 servers can't store a service's "
        "custom properties, so setting this only raises a warning.",
    )
    platform: str | None = Field(default=None, description="Emits the dataPlatformInstance aspect.")
    instance: str | None = None


class DataProductDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A data product: a curated bundle of datasets/jobs presented as a
    single discoverable asset, with its own domain/tags/owners."""

    kind: Literal["DATA_PRODUCT"]
    id: str = Field(description="Stable identifier, becomes urn:li:dataProduct:<id>.")
    name: str
    description: str | None = None
    assets: list[str] | None = Field(
        default=None,
        description=(
            "Full URNs of the entities (datasets, dataJobs, ...) that make up this product."
        ),
    )


class DataFlowDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    HasSubTypes,
    _AllowExtraFields,
):
    """A pipeline (e.g. an Airflow DAG, a dbt project run)."""

    kind: Literal["DATA_FLOW"]
    orchestrator: str = Field(
        description="e.g. 'airflow', 'dbt'. Becomes part of the dataFlow URN."
    )
    flowId: str
    cluster: str = Field(
        default="PROD", description="Deployment/cluster identifier, part of the dataFlow URN."
    )
    name: str
    description: str | None = None
    project: str | None = None
    externalUrl: str | None = None
    container: ContainerRef | None = Field(
        default=None, description="The pipeline's parent container, if any."
    )


class DataFlowRef(BaseModel):
    """Reference to a DATA_FLOW by its natural (orchestrator, flowId, cluster) key."""

    orchestrator: str
    flowId: str
    cluster: str = "PROD"


class DataFlowJobRef(DataFlowRef):
    """Reference to a DATA_JOB by its natural (orchestrator, flowId, cluster, jobId) key."""

    jobId: str


class DataJobDoc(
    HasOwners,
    HasTags,
    HasTerms,
    HasDomain,
    HasApplications,
    HasLinks,
    HasDeprecation,
    HasStructuredProps,
    _AllowExtraFields,
):
    """A task within a pipeline (DATA_FLOW).

    No `HasSubTypes` mixin: `type` below already fills that role (it was
    wired to the same `subTypes` aspect before this mixin existed), so adding
    a second `subTypes:` field would just give authors two names for one
    thing.
    """

    kind: Literal["DATA_JOB"]
    jobId: str
    dataFlow: DataFlowRef = Field(
        description="Reference to the parent DATA_FLOW this task belongs to."
    )
    name: str
    description: str | None = None
    type: str | None = Field(
        default=None, description="The job's subtype, e.g. 'RawCopy', 'Transform'."
    )
    externalUrl: str | None = None
    properties: dict[str, Any] | None = None
    container: ContainerRef | None = Field(
        default=None, description="The job's parent container, if any."
    )
    inputDatasets: list[DatasetRef] | None = None
    outputDatasets: list[DatasetRef] | None = None
    inputDataJobs: list[DataFlowJobRef] | None = Field(
        default=None,
        description=(
            "Other DATA_JOBs this one depends on -- "
            "job-to-job DAG edges with no dataset in between."
        ),
    )
    fineGrainedLineages: list[FineGrainedLineageDoc] | None = Field(
        default=None, description="Column-level lineage edges from inputDatasets to outputDatasets."
    )


class CreatedDoc(BaseModel):
    timestampMillis: int
    actor: str | None = Field(
        default=None, description="Owner name; converted to a corpuser URN if not already one."
    )


class RunEventDoc(BaseModel):
    status: DataProcessRunStatus
    timestampMillis: int
    attempt: int | None = None


class DataProcessInstanceDoc(_AllowExtraFields):
    """A single run of a DATA_JOB, with its own run-event history. For
    ongoing/incremental run events after the initial run, prefer an
    `aspectName: DATA_PROCESS_INSTANCE_RUN_EVENT` raw-aspect document instead
    of appending to `runEvents` here."""

    kind: Literal["DATA_PROCESS_INSTANCE"]
    id: str = Field(description="Stable identifier, becomes urn:li:dataProcessInstance:<id>.")
    name: str
    type: Literal["BATCH_SCHEDULED", "BATCH_AD_HOC", "STREAMING"] = "BATCH_SCHEDULED"
    externalUrl: str | None = None
    created: CreatedDoc
    parentTemplate: DataFlowJobRef = Field(
        description="Reference to the DATA_JOB this is a run of."
    )
    inputs: list[DatasetRef] | None = None
    outputs: list[DatasetRef] | None = None
    runEvents: Annotated[list[RunEventDoc], BeforeValidator(_coerce_to_list)] | None = None


class AssertionPropertiesDoc(BaseModel):
    name: str
    dbt_test: str | None = None


class SchemaFieldSpecDoc(BaseModel):
    """[DATA_SCHEMA assertions] One expected column."""

    path: str
    type: str = Field(
        default="string",
        description=f"{_COLUMN_TYPE} Put the source system's own type in 'nativeType'.",
    )
    nativeType: str | None = None


class FixedIntervalDoc(BaseModel):
    """[FRESHNESS assertions] How far back to look for an update, from the time of the check."""

    unit: CalendarInterval
    multiple: int = Field(default=1, ge=1, description="How many units.")


class AssertionAssertionDoc(BaseModel):
    """Union of the FRESHNESS / VOLUME / SQL / FIELD / DATA_SCHEMA / CUSTOM
    assertion shapes, kept flat.

    Only the fields relevant to `type` will be populated by the author; the
    assertion builder picks which ones to read based on `type`. `DATASET` is
    deliberately not a supported value -- it is deprecated upstream
    (`AssertionType.pdl`) in favor of `VOLUME`.
    """

    type: Literal["FRESHNESS", "VOLUME", "SQL", "FIELD", "DATA_SCHEMA", "CUSTOM"] = Field(
        description="Selects which fields below apply."
    )
    entityUrn: str = Field(description="Full URN of the dataset this assertion checks.")

    # FRESHNESS
    freshnessType: Literal["DATASET_CHANGE", "DATA_JOB_RUN"] | None = Field(
        default=None, description="[FRESHNESS] DATASET_CHANGE if not set."
    )
    scheduleType: Literal["CRON", "FIXED_INTERVAL", "SINCE_THE_LAST_CHECK"] | None = Field(
        default=None, description="[FRESHNESS] CRON if not set."
    )
    cron: str | None = Field(
        default=None,
        description="[FRESHNESS] cron expression. Required if scheduleType is CRON or not set.",
    )
    timezone: str | None = Field(
        default=None, description="[FRESHNESS] IANA timezone for the cron schedule. UTC if not set."
    )
    fixedInterval: FixedIntervalDoc | None = Field(
        default=None,
        description="[FRESHNESS] Required if scheduleType is FIXED_INTERVAL.",
    )

    # VOLUME
    volumeType: Literal["ROW_COUNT_TOTAL", "ROW_COUNT_CHANGE"] | None = Field(
        default=None,
        description="[VOLUME] ROW_COUNT_TOTAL if not set. Reuses 'operator'/'value'/'changeType' "
        "below.",
    )

    # SQL / VOLUME
    sqlType: Literal["METRIC", "METRIC_CHANGE"] | None = Field(
        default=None, description="[SQL] METRIC if not set."
    )
    statement: str | None = Field(default=None, description="[SQL] the SQL query to evaluate.")
    operator: AssertionOperator | None = Field(
        default=None,
        description="[SQL/FIELD_VALUES/VOLUME] If not set: GREATER_THAN for SQL, NOT_NULL for "
        "FIELD_VALUES, GREATER_THAN_OR_EQUAL_TO for VOLUME. "
        'Quote "NULL": YAML reads it as an empty value otherwise.',
    )
    value: Any | None = Field(
        default=None,
        description="[SQL/FIELD_VALUES/VOLUME] what 'operator' compares with: a list of the "
        "minimum and the maximum for BETWEEN, a list for IN and NOT_IN, nothing for NULL, "
        "NOT_NULL, IS_TRUE and IS_FALSE, one value for the others. Required, unless nothing. "
        "Only numbers for SQL and VOLUME.",
    )
    changeType: Literal["ABSOLUTE", "PERCENTAGE"] | None = Field(
        default=None, description="[SQL/VOLUME] How the change is measured."
    )

    # FIELD
    fieldType: Literal["FIELD_METRIC", "FIELD_VALUES"] | None = Field(
        default=None, description="[FIELD] FIELD_VALUES if not set."
    )
    fieldPath: str | None = Field(
        default=None, description="[FIELD] the column this assertion checks."
    )
    dataType: str | None = Field(
        default=None, description="[FIELD] the column's DataHub schema type."
    )
    nativeDataType: str | None = Field(
        default=None, description="[FIELD] the column's native source type."
    )
    metric: (
        Literal[
            "UNIQUE_COUNT",
            "UNIQUE_PERCENTAGE",
            "NULL_COUNT",
            "NULL_PERCENTAGE",
            "MIN",
            "MAX",
            "MEAN",
            "MEDIAN",
            "STDDEV",
            "NEGATIVE_COUNT",
            "NEGATIVE_PERCENTAGE",
            "ZERO_COUNT",
            "ZERO_PERCENTAGE",
            "MIN_LENGTH",
            "MAX_LENGTH",
            "EMPTY_COUNT",
            "EMPTY_PERCENTAGE",
        ]
        | None
    ) = Field(default=None, description="[FIELD, FIELD_METRIC] UNIQUE_PERCENTAGE if not set.")
    metricOperator: AssertionOperator | None = Field(
        default=None,
        description="[FIELD, FIELD_METRIC] comparison operator for 'metric'. EQUAL_TO if not set. "
        "Quote \"NULL\", as in 'operator'.",
    )
    metricValue: Any | None = Field(
        default=None,
        description="[FIELD, FIELD_METRIC] what 'metricOperator' compares with, written as "
        "'value' is. Only numbers.",
    )
    excludeNulls: bool | None = Field(
        default=None, description="[FIELD, FIELD_VALUES] ignore nulls when checking 'operator'."
    )

    # DATA_SCHEMA
    schemaFields: list[SchemaFieldSpecDoc] | None = Field(
        default=None, description="[DATA_SCHEMA] the expected columns."
    )
    compatibility: Literal["EXACT_MATCH", "SUPERSET", "SUBSET"] | None = Field(
        default=None, description="[DATA_SCHEMA] how the columns must match the expected ones."
    )

    # CUSTOM
    customType: str | None = Field(
        default=None, description="[CUSTOM] free-text assertion type name."
    )
    logic: str | None = Field(
        default=None, description="[CUSTOM] free-text description of the custom check's logic."
    )


class AssertionActionDoc(BaseModel):
    type: Literal["RAISE_INCIDENT", "RESOLVE_INCIDENT"]


class AssertionActionsDoc(BaseModel):
    """Declarative on-failure/on-success actions. Emits the `assertionActions` aspect."""

    onSuccess: list[AssertionActionDoc] | None = None
    onFailure: list[AssertionActionDoc] | None = None


class AssertionDoc(HasOwners, HasTags, _AllowExtraFields):
    """A data quality assertion (freshness, volume, SQL-based, field-level, schema, or custom check)."""  # noqa: E501

    kind: Literal["ASSERTION"]
    id: str = Field(description="Stable identifier, becomes urn:li:assertion:<id>.")
    description: str | None = None
    sourceType: Literal["NATIVE", "EXTERNAL", "INFERRED"] = "NATIVE"
    properties: AssertionPropertiesDoc | None = None
    assertion: AssertionAssertionDoc
    assertionNote: str | None = Field(
        default=None, description="Free-text note about this assertion's most recent run."
    )
    assertionActions: AssertionActionsDoc | None = None


# --- Raw aspects -------------------------------------------------------------
#
# One model per supported `aspectName`, each with the only entity reference it uses. Their
# fields are the ones that `builders/raw_aspect.py` reads.


class PartitionSpecDoc(BaseModel):
    """[Raw aspects] The part of the data that an event is about."""

    partition: str
    type: Literal["FULL_TABLE", "QUERY", "PARTITION"] | None = None


class EventGranularityDoc(BaseModel):
    """[Raw aspects] The length of the time window that an event covers."""

    unit: CalendarInterval
    multiple: int | None = Field(default=None, description="How many units. 1 if not set.")


class ValueFrequencyDoc(BaseModel):
    """[DATASET_PROFILE] How often a column holds a value."""

    value: Any = Field(
        description="Emitted as text: quote it if YAML would rewrite it, such as `1.10` or `no`."
    )
    frequency: int


class FieldProfileDoc(BaseModel):
    """[DATASET_PROFILE] The statistics of one column."""

    fieldPath: str
    uniqueCount: int | None = None
    uniqueProportion: float | None = None
    nullCount: int | None = None
    nullProportion: float | None = None
    min: str | None = Field(default=None, description="As text: quote a number or a date.")
    max: str | None = Field(default=None, description="As text: quote a number or a date.")
    sampleValues: list[str] | None = Field(
        default=None, description="As text: quote numbers and dates."
    )
    distinctValueFrequencies: list[ValueFrequencyDoc] | None = None


class UserUsageCountDoc(BaseModel):
    """[DATASET_USAGE_STATISTICS] How often a user queried the dataset."""

    user: str = Field(description="Full URN of the user.")
    count: int
    userEmail: str | None = None


class FieldUsageCountDoc(BaseModel):
    """[DATASET_USAGE_STATISTICS] How often a column was queried."""

    fieldPath: str
    count: int


class AssertionRunResultDoc(BaseModel):
    """[ASSERTION_RUN_EVENT] The outcome of the run."""

    type: Literal["INIT", "SUCCESS", "FAILURE", "ERROR"]
    nativeResults: dict[str, Any] | None = Field(
        default=None, description="What the tool that ran the assertion says, as you name it."
    )


class DataProcessInstanceRunResultDoc(BaseModel):
    """[DATA_PROCESS_INSTANCE_RUN_EVENT] The outcome of the run."""

    type: Literal["SUCCESS", "FAILURE", "SKIPPED", "UP_FOR_RETRY"]
    nativeResultType: str = Field(description="The tool the result comes from, e.g. 'airflow'.")


class RawAspectDoc(BaseModel):
    """What every raw aspect document has: a document that emits one existing DataHub
    aspect, identified by `aspectName` rather than `kind`."""

    aspectName: str
    timestampMillis: int = Field(description="When the event happened, epoch millis.")
    partitionSpec: PartitionSpecDoc | None = None


class DatasetProfileDoc(RawAspectDoc):
    """The statistics of a dataset at one time. Emits the `datasetProfile` aspect."""

    aspectName: Literal["DATASET_PROFILE"]
    dataset: DatasetRef
    eventGranularity: EventGranularityDoc | None = None
    messageId: str | None = None
    rowCount: int | None = None
    columnCount: int | None = None
    sizeInBytes: int | None = None
    fieldProfiles: list[FieldProfileDoc] | None = None


class OperationDoc(RawAspectDoc):
    """A write or another operation on a dataset. Emits the `operation` aspect."""

    aspectName: Literal["OPERATION"]
    dataset: DatasetRef
    operationType: Literal[
        "INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP", "CUSTOM", "UNKNOWN"
    ]
    lastUpdatedTimestamp: int = Field(description="When the data was changed, epoch millis.")
    eventGranularity: EventGranularityDoc | None = None
    messageId: str | None = None
    actor: str | None = Field(
        default=None, description="Owner name; converted to a corpuser URN if not already one."
    )
    customOperationType: str | None = Field(
        default=None, description="The type of operation, if operationType is CUSTOM."
    )
    numAffectedRows: int | None = None
    affectedDatasets: list[DatasetRef] | None = Field(
        default=None, description="Other datasets this operation changed."
    )
    sourceType: Literal["DATA_PROCESS", "DATA_PLATFORM"] | None = None
    customProperties: dict[str, Any] | None = None
    queries: list[str] | None = None


class DatasetUsageStatisticsDoc(RawAspectDoc):
    """How much a dataset was queried. Emits the `datasetUsageStatistics` aspect."""

    aspectName: Literal["DATASET_USAGE_STATISTICS"]
    dataset: DatasetRef
    eventGranularity: EventGranularityDoc | None = None
    messageId: str | None = None
    uniqueUserCount: int | None = None
    totalSqlQueries: int | None = None
    topSqlQueries: list[str] | None = None
    userCounts: list[UserUsageCountDoc] | None = None
    fieldCounts: list[FieldUsageCountDoc] | None = None


class AssertionRunEventDoc(RawAspectDoc):
    """A run of an assertion. Emits the `assertionRunEvent` aspect."""

    aspectName: Literal["ASSERTION_RUN_EVENT"]
    assertionUrn: str = Field(description="Full URN of the assertion that ran.")
    runId: str
    asserteeUrn: str = Field(description="Full URN of the dataset that was checked.")
    status: Literal["COMPLETE"] = "COMPLETE"
    result: AssertionRunResultDoc | None = None


class DataProcessInstanceRunEventDoc(RawAspectDoc):
    """The start or the end of a DATA_PROCESS_INSTANCE. Emits the
    `dataProcessInstanceRunEvent` aspect."""

    aspectName: Literal["DATA_PROCESS_INSTANCE_RUN_EVENT"]
    dataProcessInstanceUrn: str = Field(description="Full URN of the data process instance.")
    status: DataProcessRunStatus
    attempt: int | None = None
    durationMillis: int | None = None
    result: DataProcessInstanceRunResultDoc | None = None


# The model of each supported `aspectName`.
RAW_ASPECT_MODELS: dict[str, type[RawAspectDoc]] = {
    "DATASET_PROFILE": DatasetProfileDoc,
    "DATASET_USAGE_STATISTICS": DatasetUsageStatisticsDoc,
    "OPERATION": OperationDoc,
    "ASSERTION_RUN_EVENT": AssertionRunEventDoc,
    "DATA_PROCESS_INSTANCE_RUN_EVENT": DataProcessInstanceRunEventDoc,
}

# Matches `kinds.ENTITY_KINDS`, as `tests/unit/test_kinds.py` checks.
EntityDoc = (
    DataPlatformDoc
    | TagDoc
    | GlossaryNodeDoc
    | GlossaryTermDoc
    | StructuredPropertyDoc
    | DomainDoc
    | ApplicationDoc
    | ContainerDoc
    | DatasetDoc
    | ChartDoc
    | DashboardDoc
    | QueryDoc
    | IncidentDoc
    | DocumentDoc
    | MLFeatureTableDoc
    | MLFeatureDoc
    | MLPrimaryKeyDoc
    | MLModelGroupDoc
    | MLModelDoc
    | SemanticModelDoc
    | MetricDoc
    | RepositoryDoc
    | ApiDoc
    | AgentSkillDoc
    | AIAgentDoc
    | ServiceDoc
    | DataProductDoc
    | DataFlowDoc
    | DataJobDoc
    | DataProcessInstanceDoc
    | AssertionDoc
)

ParsedDoc = EntityDoc | RawAspectDoc
