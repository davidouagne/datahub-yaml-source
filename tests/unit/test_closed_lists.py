"""A field with a closed list accepts only its values, spelled exactly (#293, REQ-201).

Seams: `load_repository` for a document, `build_schema` for what editors check (REQ-203).
The table is Appendix A of the Input contract spec, written out: it must not follow the models.
"""

import re
import sys
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import FileScanned, LoadingFinding, ParseFailure
from datahub_yaml_source.path_entries import LocalPathEntry
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))

from generate_json_schema import build_schema


class ClosedList(NamedTuple):
    path: str  # Of the field, in the document.
    values: str
    document: str  # `VALUE` stands for the value of the field.


ASSERTION = "kind: ASSERTION\nid: a\nassertion: {{entityUrn: u, {}}}\n"
INCIDENT = "kind: INCIDENT\nid: i\nentities: [u]\n"
SERVICE = "kind: SERVICE\nid: s\ndisplayName: S\n"

CLOSED_LISTS = {
    "AIAgentSourceDoc.type": ClosedList(
        "source.type",
        "SYSTEM NATIVE EXTERNAL",
        "kind: AI_AGENT\nid: a\nname: A\nsource: {type: VALUE}\n",
    ),
    "AssertionAssertionDoc.type": ClosedList(
        "assertion.type",
        "FRESHNESS VOLUME SQL FIELD DATA_SCHEMA CUSTOM",
        ASSERTION.format("type: VALUE"),
    ),
    "AssertionAssertionDoc.volumeType": ClosedList(
        "assertion.volumeType",
        "ROW_COUNT_TOTAL ROW_COUNT_CHANGE",
        ASSERTION.format("type: VOLUME, value: 1, volumeType: VALUE"),
    ),
    "AssertionAssertionDoc.fieldType": ClosedList(
        "assertion.fieldType",
        "FIELD_METRIC FIELD_VALUES",
        ASSERTION.format("type: FIELD, fieldPath: id, fieldType: VALUE"),
    ),
    "DocumentDoc.status": ClosedList(
        "status",
        "PUBLISHED UNPUBLISHED",
        "kind: DOCUMENT\nid: d\ntitle: D\ntext: t\nstatus: VALUE\n",
    ),
    "IncidentDoc.type": ClosedList(
        "type",
        "OPERATIONAL FRESHNESS VOLUME SQL FIELD DATA_SCHEMA CUSTOM",
        INCIDENT + "type: VALUE\n",
    ),
    "IncidentSourceDoc.type": ClosedList(
        "source.type",
        "MANUAL ASSERTION_FAILURE",
        INCIDENT + "type: SQL\nsource: {type: VALUE}\n",
    ),
    "IncidentStatusDoc.state": ClosedList(
        "status.state", "ACTIVE RESOLVED", INCIDENT + "type: SQL\nstatus: {state: VALUE}\n"
    ),
    "IncidentStatusDoc.stage": ClosedList(
        "status.stage",
        "TRIAGE INVESTIGATION WORK_IN_PROGRESS FIXED NO_ACTION_REQUIRED",
        INCIDENT + "type: SQL\nstatus: {stage: VALUE}\n",
    ),
    "MLModelSourceCodeDoc.type": ClosedList(
        "sourceCode.0.type",
        "TRAINING_PIPELINE_SOURCE_CODE EVALUATION_PIPELINE_SOURCE_CODE ML_MODEL_SOURCE_CODE",
        "kind: MLMODEL\nname: m\nplatform: mlflow\n"
        "sourceCode: [{type: VALUE, sourceCodeUrl: 'https://example.org'}]\n",
    ),
    "McpServerDoc.transport": ClosedList(
        "mcpServer.transport",
        "HTTP SSE WEBSOCKET",
        SERVICE + "mcpServer: {url: 'https://example.org', transport: VALUE}\n",
    ),
    "QueryDoc.language": ClosedList(
        "language", "SQL UNKNOWN", "kind: QUERY\nid: q\nstatement: select 1\nlanguage: VALUE\n"
    ),
    "RestApiDoc.method": ClosedList(
        "restApi.method",
        "GET POST PUT PATCH DELETE HEAD OPTIONS TRACE",
        "kind: API\nid: a\nname: A\nrestApi: {method: VALUE, path: /}\n",
    ),
    "ServiceDefinitionDoc.format": ClosedList(
        "definition.format",
        "OPENAPI GRAPHQL_SDL GRPC_PROTO ASYNCAPI JSON_SCHEMA OTHER",
        SERVICE + "definition: {format: VALUE, rawSpec: x}\n",
    ),
    "ServiceDoc.lifecycle": ClosedList(
        "lifecycle", "EXPERIMENTAL PRODUCTION DEPRECATED", SERVICE + "lifecycle: VALUE\n"
    ),
    "StructuredPropertyDoc.cardinality": ClosedList(
        "cardinality",
        "SINGLE MULTIPLE",
        "kind: STRUCTURED_PROPERTY\nqualifiedName: p\nvalueType: string\ncardinality: VALUE\n",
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
    for value in closed.values.split():
        assert _findings(tmp_path, closed.document.replace("VALUE", value)) == []


@every_closed_list
def test_another_value_is_refused_with_the_allowed_ones(tmp_path: Path, field: str):
    closed = CLOSED_LISTS[field]
    values = closed.values.split()
    # A typo, and the right word in another case.
    for value in (f"{values[0]}X", values[0].lower()):
        [failure] = _findings(tmp_path, closed.document.replace("VALUE", value))

        assert isinstance(failure, ParseFailure)
        assert re.search(rf"^{re.escape(closed.path)}$", failure.cause, re.M)
        assert re.findall(r"'(\w+)'", failure.cause.split("[type=")[0]) == values


@every_closed_list
def test_the_json_schema_lists_the_values(field: str):
    model, name = field.split(".")
    described: dict[str, Any] = build_schema()["$defs"][model]["properties"][name]

    [enum] = [part["enum"] for part in [described, *described.get("anyOf", [])] if "enum" in part]

    assert enum == CLOSED_LISTS[field].values.split()


def test_every_assertion_type_is_emitted(tmp_path: Path):
    types = CLOSED_LISTS["AssertionAssertionDoc.type"].values.split()
    dataset = "'urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)'"
    (tmp_path / "a.yml").write_text(
        "---\n".join(
            f"kind: ASSERTION\nid: {name}\n"
            f"assertion: {{type: {name}, entityUrn: {dataset}, value: 1, fieldPath: id}}\n"
            for name in types
        )
    )
    source = YamlSource(
        YamlSourceConfig(path=str(tmp_path), check_credentials=False), PipelineContext(run_id="t")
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
