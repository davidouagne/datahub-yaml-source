import re
from collections.abc import Iterable
from typing import Any

from datahub.emitter.mce_builder import make_schema_field_urn
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    AssertionActionClass,
    AssertionActionsClass,
    AssertionInfoClass,
    AssertionNoteClass,
    AssertionSourceClass,
    AssertionStdParametersClass,
    AuditStampClass,
    CustomAssertionInfoClass,
    FieldAssertionInfoClass,
    FieldMetricAssertionClass,
    FieldValuesAssertionClass,
    FieldValuesFailThresholdClass,
    FixedIntervalScheduleClass,
    FreshnessAssertionInfoClass,
    FreshnessAssertionScheduleClass,
    FreshnessCronScheduleClass,
    OtherSchemaClass,
    RowCountChangeClass,
    RowCountTotalClass,
    SchemaAssertionInfoClass,
    SchemaFieldClass,
    SchemaFieldSpecClass,
    SchemaMetadataClass,
    SqlAssertionInfoClass,
    VolumeAssertionInfoClass,
)
from datahub.metadata.urns import AssertionUrn

from datahub_yaml_source.builders.assertion_parameters import comparison_parameters, expected_value
from datahub_yaml_source.builders.common import (
    DEFAULT_ACTOR_URN,
    ColumnRef,
    common_aspect_mcps,
    mcp_workunit,
    report_unknown_column_types,
    report_unknown_columns,
    schema_field_data_type,
    stringify_custom_properties,
)
from datahub_yaml_source.models import AssertionActionsDoc, AssertionDoc
from datahub_yaml_source.urns import ReferenceIndex
from datahub_yaml_source.yaml_source_report import YamlSourceReport


def _build_freshness_schedule(doc: AssertionDoc) -> FreshnessAssertionScheduleClass:
    a = doc.assertion
    if a.scheduleType == "FIXED_INTERVAL":
        if a.fixedInterval is None:
            raise ValueError(
                f"FRESHNESS assertion '{doc.id}' is missing 'fixedInterval', "
                "required by its FIXED_INTERVAL schedule."
            )
        return FreshnessAssertionScheduleClass(
            type="FIXED_INTERVAL",
            fixedInterval=FixedIntervalScheduleClass(
                unit=a.fixedInterval.unit, multiple=a.fixedInterval.multiple
            ),
        )
    if a.scheduleType == "SINCE_THE_LAST_CHECK":
        return FreshnessAssertionScheduleClass(type="SINCE_THE_LAST_CHECK")
    if not (a.cron and a.cron.strip()):
        raise ValueError(
            f"FRESHNESS assertion '{doc.id}' is missing 'cron', required by its CRON schedule "
            "(the default 'scheduleType')."
        )
    return FreshnessAssertionScheduleClass(
        type="CRON",
        cron=FreshnessCronScheduleClass(cron=a.cron, timezone=a.timezone or "UTC"),
    )


def _build_freshness_assertion(doc: AssertionDoc) -> FreshnessAssertionInfoClass:
    a = doc.assertion
    return FreshnessAssertionInfoClass(
        type=a.freshnessType or "DATASET_CHANGE",
        entity=a.entityUrn,
        schedule=_build_freshness_schedule(doc),
    )


def _parameters(
    doc: AssertionDoc, operator: str, key: str, *, numeric: bool
) -> AssertionStdParametersClass | None:
    """The parameters for `operator`, from the field `key` of the assertion."""
    try:
        return comparison_parameters(operator, getattr(doc.assertion, key), numeric=numeric)
    except ValueError as e:
        raise ValueError(
            f"{doc.assertion.type} assertion '{doc.id}': its '{key}' {e}. "
            f"The operator {operator} takes {expected_value(operator, numeric=numeric)}."
        ) from e


def _build_sql_assertion(doc: AssertionDoc) -> SqlAssertionInfoClass:
    a = doc.assertion
    operator = a.operator or "GREATER_THAN"
    return SqlAssertionInfoClass(
        type=a.sqlType or "METRIC",
        entity=a.entityUrn,
        statement=a.statement or "",
        operator=operator,
        # Required by the Avro schema, even for an operator that takes no value.
        parameters=_parameters(doc, operator, "value", numeric=True)
        or AssertionStdParametersClass(),
        changeType=a.changeType,
    )


def _build_field_assertion(doc: AssertionDoc) -> FieldAssertionInfoClass:
    a = doc.assertion
    field_spec = SchemaFieldSpecClass(
        path=a.fieldPath or "",
        type=a.dataType or "STRING",
        nativeType=a.nativeDataType or "",
    )

    field_values_assertion = None
    field_metric_assertion = None
    if a.fieldType == "FIELD_METRIC":
        metric_operator = a.metricOperator or "EQUAL_TO"
        field_metric_assertion = FieldMetricAssertionClass(
            field=field_spec,
            metric=a.metric or "UNIQUE_PERCENTAGE",
            operator=metric_operator,
            parameters=_parameters(doc, metric_operator, "metricValue", numeric=True),
        )
    else:
        operator = a.operator or "NOT_NULL"
        field_values_assertion = FieldValuesAssertionClass(
            field=field_spec,
            operator=operator,
            parameters=_parameters(doc, operator, "value", numeric=False),
            failThreshold=FieldValuesFailThresholdClass(type="COUNT", value=0),
            excludeNulls=a.excludeNulls,
        )

    return FieldAssertionInfoClass(
        type=a.fieldType or "FIELD_VALUES",
        entity=a.entityUrn,
        fieldValuesAssertion=field_values_assertion,
        fieldMetricAssertion=field_metric_assertion,
    )


_DATASET_URN_PLATFORM_RE = re.compile(r"^urn:li:dataset:\((?P<platform>urn:li:dataPlatform:[^,]+),")


def _platform_urn_from_dataset_urn(entity_urn: str) -> str:
    match = _DATASET_URN_PLATFORM_RE.match(entity_urn)
    return match.group("platform") if match else "urn:li:dataPlatform:unknown"


def _build_volume_assertion(doc: AssertionDoc) -> VolumeAssertionInfoClass:
    a = doc.assertion
    operator = a.operator or "GREATER_THAN_OR_EQUAL_TO"
    # `RowCountTotalClass.parameters` / `RowCountChangeClass.parameters` are
    # required in the Avro schema despite the generated stub typing them
    # Optional -- passing None parses fine but fails MCP validation at emit
    # time (same trap as `DeprecationClass.note`, see common.py's _deprecation()).
    parameters = _parameters(doc, operator, "value", numeric=True) or AssertionStdParametersClass()
    if a.volumeType == "ROW_COUNT_CHANGE":
        return VolumeAssertionInfoClass(
            type="ROW_COUNT_CHANGE",
            entity=a.entityUrn,
            rowCountChange=RowCountChangeClass(
                type=a.changeType or "ABSOLUTE",
                operator=operator,
                parameters=parameters,
            ),
        )
    return VolumeAssertionInfoClass(
        type="ROW_COUNT_TOTAL",
        entity=a.entityUrn,
        rowCountTotal=RowCountTotalClass(operator=operator, parameters=parameters),
    )


def _build_data_schema_assertion(doc: AssertionDoc) -> SchemaAssertionInfoClass:
    a = doc.assertion
    fields = [
        SchemaFieldClass(
            fieldPath=f.path,
            type=schema_field_data_type(f.type),
            nativeDataType=f.nativeType or f.type,
        )
        for f in (a.schemaFields or [])
    ]
    expected_schema = SchemaMetadataClass(
        schemaName=f"{doc.id}-expected-schema",
        platform=_platform_urn_from_dataset_urn(a.entityUrn),
        version=0,
        hash="",
        platformSchema=OtherSchemaClass(rawSchema=""),
        fields=fields,
    )
    return SchemaAssertionInfoClass(
        entity=a.entityUrn, schema=expected_schema, compatibility=a.compatibility
    )


def _build_custom_assertion(doc: AssertionDoc) -> CustomAssertionInfoClass:
    a = doc.assertion
    # `CustomAssertionInfoClass.field` is a schemaField URN string, not a
    # SchemaFieldSpec -- build the URN from the dataset URN + the column path.
    field_urn = make_schema_field_urn(a.entityUrn, a.fieldPath) if a.fieldPath else None
    return CustomAssertionInfoClass(
        type=a.customType or "CUSTOM", entity=a.entityUrn, field=field_urn, logic=a.logic or ""
    )


_BUILDERS = {
    "FRESHNESS": (_build_freshness_assertion, "freshnessAssertion"),
    "VOLUME": (_build_volume_assertion, "volumeAssertion"),
    "SQL": (_build_sql_assertion, "sqlAssertion"),
    "FIELD": (_build_field_assertion, "fieldAssertion"),
    "DATA_SCHEMA": (_build_data_schema_assertion, "schemaAssertion"),
    "CUSTOM": (_build_custom_assertion, "customAssertion"),
}


# The types that emit `fieldPath`; the others ignore it.
_COLUMN_TYPES = frozenset({"FIELD", "CUSTOM"})


def _build_assertion_actions(actions: AssertionActionsDoc | None) -> AssertionActionsClass | None:
    if actions is None:
        return None
    return AssertionActionsClass(
        onSuccess=[AssertionActionClass(type=a.type) for a in (actions.onSuccess or [])] or None,
        onFailure=[AssertionActionClass(type=a.type) for a in (actions.onFailure or [])] or None,
    )


def build_assertion(
    doc: AssertionDoc, index: ReferenceIndex, report: YamlSourceReport
) -> Iterable[MetadataWorkUnit]:
    build_fn, kwarg_name = _BUILDERS[doc.assertion.type]
    sub_assertion = build_fn(doc)

    context = f"ASSERTION '{doc.id}'"
    if doc.assertion.fieldPath and doc.assertion.type in _COLUMN_TYPES:
        column = ColumnRef(doc.assertion.entityUrn, doc.assertion.fieldPath)
        report_unknown_columns([column], index, report, context)

    if doc.assertion.type == "DATA_SCHEMA":
        types = [(f.path, f.type) for f in doc.assertion.schemaFields or []]
        report_unknown_column_types(types, report, context)

    entity_urn = AssertionUrn(doc.id).urn()

    custom_properties = None
    if doc.properties:
        custom_properties = stringify_custom_properties(
            {
                k: v
                for k, v in {
                    "name": doc.properties.name,
                    "dbt_test": doc.properties.dbt_test,
                }.items()
                if v is not None
            }
        )

    # The sub-assertion kwarg name is chosen from `_BUILDERS` at runtime; `Any`
    # is the honest element type for that dispatch.
    sub_assertion_kwarg: dict[str, Any] = {kwarg_name: sub_assertion}
    aspect = AssertionInfoClass(
        type=doc.assertion.type,
        description=doc.description,
        customProperties=custom_properties,
        source=AssertionSourceClass(type=doc.sourceType),
        **sub_assertion_kwarg,
    )
    yield mcp_workunit(entity_urn, aspect)

    if doc.assertionNote:
        yield mcp_workunit(
            entity_urn,
            AssertionNoteClass(
                content=doc.assertionNote,
                lastModified=AuditStampClass(time=0, actor=DEFAULT_ACTOR_URN),
            ),
        )

    actions_aspect = _build_assertion_actions(doc.assertionActions)
    if actions_aspect:
        yield mcp_workunit(entity_urn, actions_aspect)

    yield from common_aspect_mcps(entity_urn, doc, index, report, context)
