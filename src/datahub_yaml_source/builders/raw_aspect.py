"""Builders for raw aspect documents, identified by `aspectName:`.

Each supported `aspectName` has its own model and its own builder, rather than one generic
`AspectClass(**raw_dict)`: DataHub's generated aspect classes don't turn nested mappings
(e.g. `DatasetProfile.fieldProfiles`) into the classes they need, so the output would be
broken without a word. To support another aspect, add its model to `RAW_ASPECT_MODELS` and
a case to `build_raw_aspect`.
"""

from collections.abc import Iterable
from typing import Any

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    AssertionResultClass,
    AssertionRunEventClass,
    DataProcessInstanceRunEventClass,
    DataProcessInstanceRunResultClass,
    DatasetFieldProfileClass,
    DatasetFieldUsageCountsClass,
    DatasetProfileClass,
    DatasetUsageStatisticsClass,
    DatasetUserUsageCountsClass,
    OperationClass,
    PartitionSpecClass,
    TimeWindowSizeClass,
    ValueFrequencyClass,
)

from datahub_yaml_source.builders.common import (
    ColumnRef,
    mcp_workunit,
    report_unknown_columns,
    stringify_custom_properties,
)
from datahub_yaml_source.models import (
    AssertionRunEventDoc,
    DataProcessInstanceRunEventDoc,
    DatasetProfileDoc,
    DatasetUsageStatisticsDoc,
    EventGranularityDoc,
    FieldProfileDoc,
    FieldUsageCountDoc,
    OperationDoc,
    PartitionSpecDoc,
    RawAspectDoc,
)
from datahub_yaml_source.urns import ReferenceIndex, dataset_urn, owner_urn
from datahub_yaml_source.yaml_source_report import YamlSourceReport


def _values_as_text(values: dict[str, Any] | None) -> dict[str, str] | None:
    """Like `properties`, but an empty map is emitted."""
    return {} if values == {} else stringify_custom_properties(values)


def _build_field_profile(profile: FieldProfileDoc) -> DatasetFieldProfileClass:
    frequencies = [
        ValueFrequencyClass(value=str(v.value), frequency=v.frequency)
        for v in profile.distinctValueFrequencies or []
    ]
    return DatasetFieldProfileClass(
        fieldPath=profile.fieldPath,
        uniqueCount=profile.uniqueCount,
        uniqueProportion=profile.uniqueProportion,
        nullCount=profile.nullCount,
        nullProportion=profile.nullProportion,
        min=profile.min,
        max=profile.max,
        sampleValues=profile.sampleValues,
        distinctValueFrequencies=frequencies or None,
    )


def _build_event_granularity(doc: EventGranularityDoc | None) -> TimeWindowSizeClass | None:
    return TimeWindowSizeClass(unit=doc.unit, multiple=doc.multiple) if doc else None


def _build_partition_spec(doc: PartitionSpecDoc | None) -> PartitionSpecClass | None:
    return PartitionSpecClass(partition=doc.partition, type=doc.type) if doc else None


def _build_dataset_profile(doc: DatasetProfileDoc) -> DatasetProfileClass:
    return DatasetProfileClass(
        timestampMillis=doc.timestampMillis,
        eventGranularity=_build_event_granularity(doc.eventGranularity),
        partitionSpec=_build_partition_spec(doc.partitionSpec),
        messageId=doc.messageId,
        rowCount=doc.rowCount,
        columnCount=doc.columnCount,
        sizeInBytes=doc.sizeInBytes,
        fieldProfiles=[_build_field_profile(p) for p in doc.fieldProfiles or []] or None,
    )


def _build_operation(doc: OperationDoc) -> OperationClass:
    return OperationClass(
        timestampMillis=doc.timestampMillis,
        operationType=doc.operationType,
        lastUpdatedTimestamp=doc.lastUpdatedTimestamp,
        eventGranularity=_build_event_granularity(doc.eventGranularity),
        partitionSpec=_build_partition_spec(doc.partitionSpec),
        messageId=doc.messageId,
        actor=owner_urn(doc.actor) if doc.actor else None,
        customOperationType=doc.customOperationType,
        numAffectedRows=doc.numAffectedRows,
        affectedDatasets=[dataset_urn(ref) for ref in doc.affectedDatasets or []] or None,
        sourceType=doc.sourceType,
        customProperties=_values_as_text(doc.customProperties),
        queries=doc.queries,
    )


def _build_dataset_usage_statistics(
    doc: DatasetUsageStatisticsDoc,
) -> DatasetUsageStatisticsClass:
    user_counts = [
        DatasetUserUsageCountsClass(user=u.user, count=u.count, userEmail=u.userEmail)
        for u in doc.userCounts or []
    ]
    field_counts = [
        DatasetFieldUsageCountsClass(fieldPath=f.fieldPath, count=f.count)
        for f in doc.fieldCounts or []
    ]
    return DatasetUsageStatisticsClass(
        timestampMillis=doc.timestampMillis,
        eventGranularity=_build_event_granularity(doc.eventGranularity),
        partitionSpec=_build_partition_spec(doc.partitionSpec),
        messageId=doc.messageId,
        uniqueUserCount=doc.uniqueUserCount,
        totalSqlQueries=doc.totalSqlQueries,
        topSqlQueries=doc.topSqlQueries,
        userCounts=user_counts or None,
        fieldCounts=field_counts or None,
    )


def _build_assertion_run_event(doc: AssertionRunEventDoc) -> AssertionRunEventClass:
    result = None
    if doc.result:
        result = AssertionResultClass(
            type=doc.result.type,
            nativeResults=_values_as_text(doc.result.nativeResults),
        )
    return AssertionRunEventClass(
        timestampMillis=doc.timestampMillis,
        runId=doc.runId,
        asserteeUrn=doc.asserteeUrn,
        assertionUrn=doc.assertionUrn,
        status=doc.status,
        result=result,
        partitionSpec=_build_partition_spec(doc.partitionSpec),
    )


def _build_data_process_instance_run_event(
    doc: DataProcessInstanceRunEventDoc,
) -> DataProcessInstanceRunEventClass:
    result = None
    if doc.result:
        result = DataProcessInstanceRunResultClass(
            type=doc.result.type, nativeResultType=doc.result.nativeResultType
        )
    return DataProcessInstanceRunEventClass(
        timestampMillis=doc.timestampMillis,
        status=doc.status,
        attempt=doc.attempt,
        durationMillis=doc.durationMillis,
        result=result,
        partitionSpec=_build_partition_spec(doc.partitionSpec),
    )


def build_raw_aspect(
    doc: RawAspectDoc, index: ReferenceIndex, report: YamlSourceReport
) -> Iterable[MetadataWorkUnit]:
    def check_columns(
        urn: str, entries: Iterable[FieldProfileDoc | FieldUsageCountDoc] | None
    ) -> None:
        columns = [ColumnRef(urn, entry.fieldPath) for entry in entries or []]
        report_unknown_columns(columns, index, report, f"RAW_ASPECT '{doc.aspectName}'")

    match doc:
        case DatasetProfileDoc():
            urn = dataset_urn(doc.dataset)
            check_columns(urn, doc.fieldProfiles)
            yield mcp_workunit(urn, _build_dataset_profile(doc))
        case DatasetUsageStatisticsDoc():
            urn = dataset_urn(doc.dataset)
            check_columns(urn, doc.fieldCounts)
            yield mcp_workunit(urn, _build_dataset_usage_statistics(doc))
        case OperationDoc():
            yield mcp_workunit(dataset_urn(doc.dataset), _build_operation(doc))
        case AssertionRunEventDoc():
            yield mcp_workunit(doc.assertionUrn, _build_assertion_run_event(doc))
        case DataProcessInstanceRunEventDoc():
            yield mcp_workunit(
                doc.dataProcessInstanceUrn, _build_data_process_instance_run_event(doc)
            )
        case _:
            raise NotImplementedError(f"No builder for {type(doc).__name__}")
