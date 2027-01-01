"""A field with a closed list accepts only its values, spelled exactly (#293, #294, REQ-201).

Seams: `load_repository` for a document, `build_schema` for what editors check (REQ-203).
The table is Appendix A of the Input contract spec. The values expected are the ones of the
installed DataHub client, which CI runs at both ends of our requirement: a value that a new
client adds fails these tests, not a user's run (REQ-202).
"""

import re
import sys
from enum import Enum
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from datahub.api.entities.structuredproperties.structuredproperties import AllowedTypes
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.metadata.schema_classes import (
    AIAgentSourceTypeClass,
    AssertionActionTypeClass,
    AssertionResultTypeClass,
    AssertionRunStatusClass,
    AssertionSourceTypeClass,
    AssertionStdOperatorClass,
    AssertionTypeClass,
    AssertionValueChangeTypeClass,
    CalendarIntervalClass,
    ChartTypeClass,
    DataProcessRunStatusClass,
    DataProcessTypeClass,
    DocumentStateClass,
    FabricTypeClass,
    FieldAssertionTypeClass,
    FieldMetricTypeClass,
    FreshnessAssertionScheduleTypeClass,
    FreshnessAssertionTypeClass,
    HttpMethodClass,
    IncidentSourceTypeClass,
    IncidentStageClass,
    IncidentStateClass,
    IncidentTypeClass,
    McpTransportClass,
    MLFeatureDataTypeClass,
    OperationSourceTypeClass,
    OperationTypeClass,
    OwnershipTypeClass,
    PartitionTypeClass,
    PlatformTypeClass,
    PropertyCardinalityClass,
    QueryLanguageClass,
    QuerySourceClass,
    RunResultTypeClass,
    SchemaAssertionCompatibilityClass,
    SemanticFieldTypeClass,
    ServiceDefinitionFormatClass,
    ServiceLifecycleClass,
    SourceCodeUrlTypeClass,
    SqlAssertionTypeClass,
    VolumeAssertionTypeClass,
)

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import FileScanned, LoadingFinding, ParseFailure
from datahub_yaml_source.path_entries import LocalPathEntry
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))

from generate_json_schema import build_schema


class ClosedList(NamedTuple):
    path: str  # Of the field, in the document.
    client: type  # The class of the client that has the values.
    document: str  # `VALUE` stands for the value of the field.
    left_out: frozenset[str] = frozenset()  # Values of the client refused on purpose.

    @property
    def values(self) -> set[str]:
        return _client_values(self.client) - self.left_out


def _client_values(client: type) -> set[str]:
    if issubclass(client, Enum):
        return {member.value for member in client}
    return {value for name, value in vars(client).items() if not name.startswith("_")}


ASSERTION = "kind: ASSERTION\nid: a\nassertion: {{entityUrn: u, {}}}\n"
INCIDENT = "kind: INCIDENT\nid: i\nentities: [u]\n"
SERVICE = "kind: SERVICE\nid: s\ndisplayName: S\n"
DATASET = "kind: DATASET\nplatform: postgres\nname: t\n"
MLMODEL = "kind: MLMODEL\nplatform: mlflow\nname: m\n"
SEMANTIC_MODEL = "kind: SEMANTIC_MODEL\nplatform: dbt\npath: p\nid: s\n"
INSTANCE = (
    "kind: DATA_PROCESS_INSTANCE\nid: i\nname: I\ncreated: {timestampMillis: 1}\n"
    "parentTemplate: {orchestrator: airflow, flowId: f, jobId: j}\n"
)
PROFILE = "aspectName: DATASET_PROFILE\ntimestampMillis: 1\ndataset: {platform: p, name: n}\n"
OPERATION = (
    "aspectName: OPERATION\ntimestampMillis: 1\ndataset: {platform: p, name: n}\n"
    "lastUpdatedTimestamp: 1\n"
)
ASSERTION_RUN = (
    "aspectName: ASSERTION_RUN_EVENT\ntimestampMillis: 1\nassertionUrn: urn:li:assertion:a\n"
    "runId: r\nasserteeUrn: u\n"
)
INSTANCE_RUN = (
    "aspectName: DATA_PROCESS_INSTANCE_RUN_EVENT\ntimestampMillis: 1\n"
    "dataProcessInstanceUrn: urn:li:dataProcessInstance:i\n"
)

CLOSED_LISTS = {
    "AIAgentSourceDoc.type": ClosedList(
        "source.type",
        AIAgentSourceTypeClass,
        "kind: AI_AGENT\nid: a\nname: A\nsource: {type: VALUE}\n",
    ),
    "AssertionAssertionDoc.type": ClosedList(
        "assertion.type",
        AssertionTypeClass,
        ASSERTION.format("type: VALUE"),
        frozenset({"DATASET"}),  # Deprecated by DataHub in favor of VOLUME.
    ),
    "AssertionAssertionDoc.volumeType": ClosedList(
        "assertion.volumeType",
        VolumeAssertionTypeClass,
        ASSERTION.format("type: VOLUME, value: 1, volumeType: VALUE"),
        # The model has no field for the segment that they need.
        frozenset(
            {"INCREMENTING_SEGMENT_ROW_COUNT_TOTAL", "INCREMENTING_SEGMENT_ROW_COUNT_CHANGE"}
        ),
    ),
    "AssertionAssertionDoc.fieldType": ClosedList(
        "assertion.fieldType",
        FieldAssertionTypeClass,
        ASSERTION.format("type: FIELD, fieldPath: id, fieldType: VALUE"),
    ),
    "DocumentDoc.status": ClosedList(
        "status",
        DocumentStateClass,
        "kind: DOCUMENT\nid: d\ntitle: D\ntext: t\nstatus: VALUE\n",
    ),
    "IncidentDoc.type": ClosedList(
        "type",
        IncidentTypeClass,
        INCIDENT + "type: VALUE\n",
    ),
    "IncidentSourceDoc.type": ClosedList(
        "source.type",
        IncidentSourceTypeClass,
        INCIDENT + "type: SQL\nsource: {type: VALUE}\n",
    ),
    "IncidentStatusDoc.state": ClosedList(
        "status.state", IncidentStateClass, INCIDENT + "type: SQL\nstatus: {state: VALUE}\n"
    ),
    "IncidentStatusDoc.stage": ClosedList(
        "status.stage",
        IncidentStageClass,
        INCIDENT + "type: SQL\nstatus: {stage: VALUE}\n",
    ),
    "MLModelSourceCodeDoc.type": ClosedList(
        "sourceCode.0.type",
        SourceCodeUrlTypeClass,
        "kind: MLMODEL\nname: m\nplatform: mlflow\n"
        "sourceCode: [{type: VALUE, sourceCodeUrl: 'https://example.org'}]\n",
    ),
    "McpServerDoc.transport": ClosedList(
        "mcpServer.transport",
        McpTransportClass,
        SERVICE + "mcpServer: {url: 'https://example.org', transport: VALUE}\n",
    ),
    "QueryDoc.language": ClosedList(
        "language", QueryLanguageClass, "kind: QUERY\nid: q\nstatement: select 1\nlanguage: VALUE\n"
    ),
    "RestApiDoc.method": ClosedList(
        "restApi.method",
        HttpMethodClass,
        "kind: API\nid: a\nname: A\nrestApi: {method: VALUE, path: /}\n",
    ),
    "ServiceDefinitionDoc.format": ClosedList(
        "definition.format",
        ServiceDefinitionFormatClass,
        SERVICE + "definition: {format: VALUE, rawSpec: x}\n",
    ),
    "ServiceDoc.lifecycle": ClosedList(
        "lifecycle", ServiceLifecycleClass, SERVICE + "lifecycle: VALUE\n"
    ),
    "StructuredPropertyDoc.cardinality": ClosedList(
        "cardinality",
        PropertyCardinalityClass,
        "kind: STRUCTURED_PROPERTY\nqualifiedName: p\nvalueType: string\ncardinality: VALUE\n",
    ),
    "AssertionDoc.sourceType": ClosedList(
        "sourceType",
        AssertionSourceTypeClass,
        ASSERTION.format("type: CUSTOM") + "sourceType: VALUE\n",
    ),
    "AssertionActionDoc.type": ClosedList(
        "assertionActions.onFailure.0.type",
        AssertionActionTypeClass,
        ASSERTION.format("type: CUSTOM") + "assertionActions: {onFailure: [{type: VALUE}]}\n",
    ),
    # Quoted: YAML reads a bare NULL as an empty value.
    "AssertionAssertionDoc.operator": ClosedList(
        "assertion.operator",
        AssertionStdOperatorClass,
        ASSERTION.format("type: SQL, operator: 'VALUE'"),
    ),
    "AssertionAssertionDoc.metricOperator": ClosedList(
        "assertion.metricOperator",
        AssertionStdOperatorClass,
        ASSERTION.format("type: FIELD, fieldType: FIELD_METRIC, metricOperator: 'VALUE'"),
    ),
    "AssertionAssertionDoc.metric": ClosedList(
        "assertion.metric",
        FieldMetricTypeClass,
        ASSERTION.format("type: FIELD, fieldType: FIELD_METRIC, metric: VALUE"),
    ),
    "AssertionAssertionDoc.changeType": ClosedList(
        "assertion.changeType",
        AssertionValueChangeTypeClass,
        ASSERTION.format("type: SQL, changeType: VALUE"),
    ),
    "AssertionAssertionDoc.compatibility": ClosedList(
        "assertion.compatibility",
        SchemaAssertionCompatibilityClass,
        ASSERTION.format("type: DATA_SCHEMA, compatibility: VALUE"),
    ),
    "AssertionAssertionDoc.freshnessType": ClosedList(
        "assertion.freshnessType",
        FreshnessAssertionTypeClass,
        ASSERTION.format("type: FRESHNESS, freshnessType: VALUE"),
    ),
    "AssertionAssertionDoc.scheduleType": ClosedList(
        "assertion.scheduleType",
        FreshnessAssertionScheduleTypeClass,
        ASSERTION.format("type: FRESHNESS, scheduleType: VALUE"),
    ),
    "FixedIntervalDoc.unit": ClosedList(
        "assertion.fixedInterval.unit",
        CalendarIntervalClass,
        ASSERTION.format(
            "type: FRESHNESS, scheduleType: FIXED_INTERVAL, fixedInterval: {unit: VALUE}"
        ),
    ),
    "AssertionAssertionDoc.sqlType": ClosedList(
        "assertion.sqlType", SqlAssertionTypeClass, ASSERTION.format("type: SQL, sqlType: VALUE")
    ),
    "ChartDoc.chartType": ClosedList(
        "chartType", ChartTypeClass, "kind: CHART\nplatform: superset\nname: c\nchartType: VALUE\n"
    ),
    "DataPlatformDoc.type": ClosedList(
        "type", PlatformTypeClass, "kind: DATA_PLATFORM\nname: p\ntype: VALUE\n"
    ),
    "DataProcessInstanceDoc.type": ClosedList(
        "type", DataProcessTypeClass, INSTANCE + "type: VALUE\n"
    ),
    "RunEventDoc.status": ClosedList(
        "runEvents.0.status",
        DataProcessRunStatusClass,
        INSTANCE + "runEvents: [{status: VALUE, timestampMillis: 1}]\n",
    ),
    "MLFeatureDoc.dataType": ClosedList(
        "dataType",
        MLFeatureDataTypeClass,
        "kind: MLFEATURE\nfeatureNamespace: ns\nname: f\ndataType: VALUE\n",
    ),
    "MLPrimaryKeyDoc.dataType": ClosedList(
        "dataType",
        MLFeatureDataTypeClass,
        "kind: MLPRIMARY_KEY\nfeatureNamespace: ns\nname: k\nsources: []\ndataType: VALUE\n",
    ),
    "OwnerEntry.type": ClosedList(
        "owners.OwnerEntry.type",
        OwnershipTypeClass,
        "kind: TAG\nname: t\nowners: {owner: o, type: VALUE}\n",
    ),
    "QueryDoc.source": ClosedList(
        "source", QuerySourceClass, "kind: QUERY\nid: q\nstatement: select 1\nsource: VALUE\n"
    ),
    "SemanticFieldSpecDoc.semanticType": ClosedList(
        "datasets.0.schema.0.semanticType",
        SemanticFieldTypeClass,
        SEMANTIC_MODEL + "datasets: [{alias: a, schema: [{fieldPath: f, semanticType: VALUE}]}]\n",
    ),
    "StructuredPropertyDoc.valueType": ClosedList(
        "valueType", AllowedTypes, "kind: STRUCTURED_PROPERTY\nqualifiedName: p\nvalueType: VALUE\n"
    ),
    # Raw aspects.
    "EventGranularityDoc.unit": ClosedList(
        "eventGranularity.unit",
        CalendarIntervalClass,
        PROFILE + "eventGranularity: {unit: VALUE}\n",
    ),
    "PartitionSpecDoc.type": ClosedList(
        "partitionSpec.type",
        PartitionTypeClass,
        PROFILE + "partitionSpec: {partition: p, type: VALUE}\n",
    ),
    "OperationDoc.operationType": ClosedList(
        "operationType", OperationTypeClass, OPERATION + "operationType: VALUE\n"
    ),
    "OperationDoc.sourceType": ClosedList(
        "sourceType",
        OperationSourceTypeClass,
        OPERATION + "operationType: INSERT\nsourceType: VALUE\n",
    ),
    "AssertionRunEventDoc.status": ClosedList(
        "status", AssertionRunStatusClass, ASSERTION_RUN + "status: VALUE\n"
    ),
    "AssertionRunResultDoc.type": ClosedList(
        "result.type", AssertionResultTypeClass, ASSERTION_RUN + "result: {type: VALUE}\n"
    ),
    "DataProcessInstanceRunEventDoc.status": ClosedList(
        "status", DataProcessRunStatusClass, INSTANCE_RUN + "status: VALUE\n"
    ),
    "DataProcessInstanceRunResultDoc.type": ClosedList(
        "result.type",
        RunResultTypeClass,
        INSTANCE_RUN + "status: COMPLETE\nresult: {type: VALUE, nativeResultType: airflow}\n",
    ),
    # Every `env`, the ones inside references included.
    "DatasetDoc.env": ClosedList("env", FabricTypeClass, DATASET + "env: VALUE\n"),
    "DatasetRef.env": ClosedList(
        "logicalParent.env",
        FabricTypeClass,
        DATASET + "logicalParent: {platform: p, name: n, env: VALUE}\n",
    ),
    "DatasetFieldRef.env": ClosedList(
        "upstreamLineage.fineGrainedLineages.0.downstream.env",
        FabricTypeClass,
        DATASET + "upstreamLineage: {fineGrainedLineages: "
        "[{downstream: {platform: p, name: n, fieldPath: f, env: VALUE}}]}\n",
    ),
    "QuerySubjectRef.env": ClosedList(
        "subjects.0.env",
        FabricTypeClass,
        "kind: QUERY\nid: q\nstatement: select 1\nsubjects: [{platform: p, name: n, env: VALUE}]\n",
    ),
    "ContainerDoc.env": ClosedList(
        "env", FabricTypeClass, "kind: CONTAINER\nplatform: p\nname: c\nenv: VALUE\n"
    ),
    "ContainerRef.env": ClosedList(
        "container.env", FabricTypeClass, DATASET + "container: {platform: p, env: VALUE}\n"
    ),
    "MLModelDoc.env": ClosedList("env", FabricTypeClass, MLMODEL + "env: VALUE\n"),
    "MLModelRef.env": ClosedList(
        "dependencies.models.0.env",
        FabricTypeClass,
        "kind: AI_AGENT\nid: a\nname: A\n"
        "dependencies: {models: [{platform: p, name: n, env: VALUE}]}\n",
    ),
    "MLModelGroupDoc.env": ClosedList(
        "env", FabricTypeClass, "kind: MLMODEL_GROUP\nplatform: mlflow\nname: g\nenv: VALUE\n"
    ),
    "MLModelGroupRef.env": ClosedList(
        "modelGroup.env",
        FabricTypeClass,
        MLMODEL + "modelGroup: {platform: p, name: n, env: VALUE}\n",
    ),
    "SemanticModelDatasetDoc.env": ClosedList(
        "datasets.0.env", FabricTypeClass, SEMANTIC_MODEL + "datasets: [{alias: a, env: VALUE}]\n"
    ),
}

every_closed_list = pytest.mark.parametrize("field", CLOSED_LISTS)


def _findings(tmp_path: Path, text: str) -> list[LoadingFinding]:
    (tmp_path / "a.yml").write_text(text)
    findings: list[LoadingFinding] = []
    load_repository([LocalPathEntry(str(tmp_path))], findings.append)
    return [f for f in findings if not isinstance(f, FileScanned)]


@every_closed_list
def test_each_value_of_the_list_is_accepted(tmp_path: Path, field: str):
    closed = CLOSED_LISTS[field]
    for value in closed.values:
        assert _findings(tmp_path, closed.document.replace("VALUE", value)) == []


@every_closed_list
def test_another_value_is_refused_with_the_allowed_ones(tmp_path: Path, field: str):
    closed = CLOSED_LISTS[field]
    word = min(closed.values)
    # A typo, and the right word in another case.
    for value in (f"{word}X", word.swapcase()):
        [failure] = _findings(tmp_path, closed.document.replace("VALUE", value))

        assert isinstance(failure, ParseFailure)
        assert re.search(rf"^{re.escape(closed.path)}$", failure.cause, re.M)
        assert set(re.findall(r"'(\w+)'", failure.cause.split("[type=")[0])) == closed.values


@every_closed_list
def test_the_json_schema_lists_the_values(field: str):
    model, name = field.split(".")
    described: dict[str, Any] = build_schema()["$defs"][model]["properties"][name]

    # A list of one value is a `const`.
    [values] = [
        part.get("enum") or [part["const"]]
        for part in [described, *described.get("anyOf", [])]
        if "enum" in part or "const" in part
    ]

    assert set(values) == CLOSED_LISTS[field].values


def test_every_env_has_the_list():
    models = {
        f"{name}.env"
        for name, model in build_schema()["$defs"].items()
        if "env" in model["properties"]
    }

    assert models == {field for field in CLOSED_LISTS if field.endswith(".env")}


def test_a_value_left_out_is_one_of_the_client():
    for closed in CLOSED_LISTS.values():
        assert closed.left_out <= _client_values(closed.client)


def test_a_list_of_owners_is_checked_too(tmp_path: Path):
    [failure] = _findings(
        tmp_path, "kind: TAG\nname: t\nowners: [{owner: o, type: DATA_STEWART}]\n"
    )

    assert isinstance(failure, ParseFailure)
    assert "'DATA_STEWARD'" in failure.cause


def test_every_assertion_type_is_emitted(tmp_path: Path):
    types = CLOSED_LISTS["AssertionAssertionDoc.type"].values
    dataset = "'urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)'"
    (tmp_path / "a.yml").write_text(
        "---\n".join(
            f"kind: ASSERTION\nid: {name}\n"
            f"assertion: {{type: {name}, entityUrn: {dataset}, value: 1, fieldPath: id, "
            "cron: '0 8 * * *'}\n"
            for name in types
        )
    )
    source = YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=False
        ),
        PipelineContext(run_id="t"),
    )

    emitted = {wu.get_urn() for wu in source.get_workunits_internal()}

    assert emitted == {f"urn:li:assertion:{name}" for name in types}


def test_the_document_is_skipped_by_a_normal_run_and_fails_a_strict_one(tmp_path: Path):
    (tmp_path / "a.yml").write_text(f"{INCIDENT}type: SQLL\n---\nkind: TAG\nname: pii\n")

    def source(strict: bool) -> YamlSource:
        config = YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        )
        return YamlSource(config, PipelineContext(run_id="t"))

    normal = source(strict=False)
    assert {wu.get_urn() for wu in normal.get_workunits()} == {"urn:li:tag:pii"}
    assert len(normal.report.document_problems) == 1

    emitted = []
    with pytest.raises(ConfigurationError, match="'OPERATIONAL'"):
        for wu in source(strict=True).get_workunits():
            emitted.append(wu)
    assert emitted == []
