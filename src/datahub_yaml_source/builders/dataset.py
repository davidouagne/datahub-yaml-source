from collections.abc import Iterable

from datahub.emitter.mce_builder import make_schema_field_urn
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    DatasetLineageTypeClass,
    EdgeClass,
    ForeignKeyConstraintClass,
    LogicalParentClass,
    OtherSchemaClass,
    SchemaFieldClass,
    SchemaMetadataClass,
    UpstreamClass,
    UpstreamLineageClass,
    ViewPropertiesClass,
)
from datahub.sdk.dataset import Dataset

from datahub_yaml_source.builders.common import (
    ColumnRef,
    build_fine_grained_lineage_list,
    common_aspect_mcps,
    common_sdk_kwargs,
    fine_grained_lineage_columns,
    mcp_workunit,
    report_unknown_columns,
    schema_field_data_type,
    stringify_custom_properties,
)
from datahub_yaml_source.models import (
    DatasetDoc,
    ForeignKeyDoc,
    SchemaBlock,
    SchemaFieldDoc,
    UpstreamLineageDoc,
    ViewPropertiesDoc,
)
from datahub_yaml_source.urns import ReferenceIndex, container_key, data_platform_urn, dataset_urn
from datahub_yaml_source.yaml_source_report import YamlSourceReport


def _build_schema_field(field_doc: SchemaFieldDoc) -> SchemaFieldClass:
    return SchemaFieldClass(
        fieldPath=field_doc.fieldPath,
        type=schema_field_data_type(field_doc.type),
        nativeDataType=field_doc.nativeDataType or field_doc.type,
        description=field_doc.description,
        nullable=bool(field_doc.nullable) if field_doc.nullable is not None else False,
        isPartOfKey=field_doc.partOfKey,
    )


def _build_foreign_key(fk: ForeignKeyDoc) -> ForeignKeyConstraintClass:
    return ForeignKeyConstraintClass(
        name=fk.name,
        sourceFields=[make_schema_field_urn(dataset_urn(f), f.fieldPath) for f in fk.sourceFields],
        foreignFields=[
            make_schema_field_urn(dataset_urn(f), f.fieldPath) for f in fk.foreignFields
        ],
        foreignDataset=dataset_urn(fk.foreignDataset),
    )


def build_schema_metadata(
    name: str, platform: str, schema_block: SchemaBlock
) -> SchemaMetadataClass:
    return SchemaMetadataClass(
        schemaName=name,
        platform=data_platform_urn(platform),
        version=0,
        hash="",
        platformSchema=OtherSchemaClass(rawSchema=""),
        fields=[_build_schema_field(f) for f in schema_block.fields],
        foreignKeys=(
            [_build_foreign_key(fk) for fk in schema_block.foreignKeys]
            if schema_block.foreignKeys
            else None
        ),
    )


def build_upstream_lineage(doc: UpstreamLineageDoc) -> UpstreamLineageClass:
    upstreams = [
        UpstreamClass(dataset=dataset_urn(entry.dataset), type=DatasetLineageTypeClass.TRANSFORMED)
        for entry in doc.upstreams
    ]

    fine_grained = build_fine_grained_lineage_list(doc.fineGrainedLineages)

    return UpstreamLineageClass(upstreams=upstreams, fineGrainedLineages=fine_grained)


def build_view_properties(doc: ViewPropertiesDoc) -> ViewPropertiesClass:
    return ViewPropertiesClass(
        materialized=doc.materialized,
        viewLogic=doc.viewLogic,
        viewLanguage=doc.viewLanguage,
        formattedViewLogic=doc.formattedViewLogic,
    )


def _foreign_keys(doc: DatasetDoc) -> list[ForeignKeyDoc]:
    return (doc.schema_block.foreignKeys or []) if doc.schema_block else []


def _referenced_columns(doc: DatasetDoc) -> list[ColumnRef]:
    """Every column the document's foreign keys and lineage name."""
    lineage = doc.upstreamLineage.fineGrainedLineages if doc.upstreamLineage else None
    return [
        ColumnRef(dataset_urn(ref), ref.fieldPath)
        for fk in _foreign_keys(doc)
        for ref in (*fk.sourceFields, *fk.foreignFields)
    ] + fine_grained_lineage_columns(lineage)


def build_dataset(
    doc: DatasetDoc, index: ReferenceIndex, report: YamlSourceReport
) -> Iterable[MetadataWorkUnit]:
    context = f"DATASET '{doc.name}'"
    common = common_sdk_kwargs(doc, index, report, context)

    if doc.container is not None:
        if not index.has_container(doc.container):
            report.report_dangling_reference(
                f"{context} references an undeclared container "
                f"(platform={doc.container.platform}, database={doc.container.database}, "
                f"schema={doc.container.schema_name})"
            )
        # `parent_container=` defaults to a private `Unset` sentinel, not `None`;
        # passing `None` emits an unwanted empty `browsePathsV2` (see _PLANNING.md).
        # Only include it when a container is actually declared -- same as chart.py.
        common["parent_container"] = container_key(doc.container)

    schema_metadata = None
    if doc.schema_block is not None:
        schema_metadata = build_schema_metadata(doc.name, doc.platform, doc.schema_block)

    upstreams = build_upstream_lineage(doc.upstreamLineage) if doc.upstreamLineage else None
    report_unknown_columns(_referenced_columns(doc), index, report, context)
    for fk in _foreign_keys(doc):
        foreign_urn = dataset_urn(fk.foreignDataset)
        if not index.has_dataset(foreign_urn):
            report.report_dangling_reference(
                f"{context} foreign key '{fk.name}' references an undeclared dataset {foreign_urn}"
            )

    dataset = Dataset(
        platform=doc.platform,
        name=doc.name,
        platform_instance=doc.instance,
        env=doc.env,
        description=doc.description,
        display_name=doc.displayName,
        external_url=doc.externalUrl,
        custom_properties=stringify_custom_properties(doc.properties),
        schema=schema_metadata,
        upstreams=upstreams,
        view_definition=(build_view_properties(doc.viewProperties) if doc.viewProperties else None),
        parse_view_lineage=False,
        **common,
    )
    yield from dataset.as_workunits()

    # Column-level metadata (Phase 3): tags/glossaryTerms/deprecation/
    # structuredProperties on an individual schema.fields[] entry, emitted on
    # the schemaField entity URN -- never editableSchemaMetadata, which is
    # UI-owned. Emitted after the dataset's own workunits above so the field
    # already exists (via schemaMetadata) when these annotations land.
    if doc.schema_block is not None:
        entity_urn = dataset_urn(doc)
        for field in doc.schema_block.fields:
            field_urn = make_schema_field_urn(entity_urn, field.fieldPath)
            field_context = f"{context} field '{field.fieldPath}'"
            yield from common_aspect_mcps(field_urn, field, index, report, field_context)

    yield from _build_logical_parent(doc, index, report, context)


def _logical_parent(destination_urn: str) -> LogicalParentClass:
    return LogicalParentClass(parent=EdgeClass(destinationUrn=destination_urn))


def declares_column_logical_parents(doc: DatasetDoc) -> bool:
    """Whether `doc` declares column-level links next to a dataset-level one.

    Without the dataset-level link, `_build_logical_parent` skips them all. A
    link to a column its declared parent lacks is skipped too, but this doesn't
    check that: it reads the document alone.
    """
    if doc.logicalParent is None or doc.schema_block is None:
        return False
    return any(f.logicalParent is not None for f in doc.schema_block.fields)


def _build_logical_parent(
    doc: DatasetDoc, index: ReferenceIndex, report: YamlSourceReport, context: str
) -> Iterable[MetadataWorkUnit]:
    """The logicalParent aspect, on the dataset and on each mapped column.

    DataHub writes it on the physical *child* only (relationship
    `PhysicalInstanceOf`); the logical model itself carries nothing. A column
    link needs the dataset link to know which logical model its fieldPath is on.
    """
    fields = doc.schema_block.fields if doc.schema_block is not None else []
    mapped = [(f.fieldPath, f.logicalParent) for f in fields if f.logicalParent is not None]

    if doc.logicalParent is None:
        if mapped:
            report.report_skipped_column_link(
                f"{context} maps column(s) "
                f"{', '.join(repr(path) for path, _ in mapped)} to a logical parent "
                "but declares no dataset-level logicalParent"
            )
        return

    entity_urn = dataset_urn(doc)
    parent_urn = dataset_urn(doc.logicalParent)
    parent_declared = index.has_dataset(parent_urn)
    if not parent_declared:
        report.report_dangling_reference(
            f"{context} references an undeclared logicalParent "
            f"(platform={doc.logicalParent.platform}, name={doc.logicalParent.name})"
        )
    yield mcp_workunit(entity_urn, _logical_parent(parent_urn))

    for field_path, parent_field in mapped:
        # A declared parent lists its columns: a link to any other column is one
        # GMS rejects with 422, taking its whole batch down. An undeclared parent
        # may live in another repository: its columns are unknown, so emit.
        if parent_declared and not index.has_dataset_field(parent_urn, parent_field):
            report.report_skipped_column_link(
                f"{context} field '{field_path}' references logicalParent column "
                f"'{parent_field}', not declared on {doc.logicalParent.name}"
            )
            continue
        yield mcp_workunit(
            make_schema_field_urn(entity_urn, field_path),
            _logical_parent(make_schema_field_urn(parent_urn, parent_field)),
        )
