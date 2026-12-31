"""Timeseries events that the server can't tell apart are reported (#347). Seam:
`YamlSource.get_workunits_internal`.

What tells two events apart was observed on real servers, by sending pairs of events that
differ by one field: see the issue.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

DATASET = {"dataset": {"platform": "postgres", "name": "t"}}
DATASET_URN = "urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)"
ASSERTION_URN = "urn:li:assertion:a"
RUN_URN = "urn:li:dataProcessInstance:r"

PROFILE = {"aspectName": "DATASET_PROFILE", **DATASET, "timestampMillis": 1}
OPERATION = {
    "aspectName": "OPERATION",
    **DATASET,
    "timestampMillis": 1,
    "operationType": "INSERT",
    "lastUpdatedTimestamp": 1,
}
USAGE = {"aspectName": "DATASET_USAGE_STATISTICS", **DATASET, "timestampMillis": 1}
ASSERTION_RUN = {
    "aspectName": "ASSERTION_RUN_EVENT",
    "assertionUrn": ASSERTION_URN,
    "timestampMillis": 1,
    "runId": "a",
    "asserteeUrn": DATASET_URN,
}
PROCESS_RUN = {
    "aspectName": "DATA_PROCESS_INSTANCE_RUN_EVENT",
    "dataProcessInstanceUrn": RUN_URN,
    "timestampMillis": 1,
    "status": "STARTED",
}


def _source(tmp_path: Path, *documents: dict[str, Any], strict: bool = False) -> YamlSource:
    (tmp_path / "documents.yml").write_text(yaml.safe_dump_all(documents), encoding="utf-8")
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


@pytest.mark.parametrize(
    ("event", "change", "aspect", "urn"),
    [
        (PROFILE, {"rowCount": 2}, "datasetProfile", DATASET_URN),
        (OPERATION, {"operationType": "DELETE"}, "operation", DATASET_URN),
        (USAGE, {"totalSqlQueries": 2}, "datasetUsageStatistics", DATASET_URN),
        (ASSERTION_RUN, {"runId": "b"}, "assertionRunEvent", ASSERTION_URN),
        (PROCESS_RUN, {"status": "COMPLETE"}, "dataProcessInstanceRunEvent", RUN_URN),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_events_of_one_time_are_reported_and_all_emitted(
    tmp_path: Path, event: dict[str, Any], change: dict[str, Any], aspect: str, urn: str
):
    source = _source(tmp_path, event, event | change)

    workunits = list(source.get_workunits_internal())

    assert [wu.metadata.aspectName for wu in workunits] == [aspect, aspect]
    assert source.report.document_problems == [f"2 {aspect} events of {urn} at timestampMillis 1"]


PARTITION = {"partition": "p", "type": "PARTITION"}


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({"partitionSpec": PARTITION}, {"partitionSpec": PARTITION | {"type": "QUERY"}}),
        ({}, {"partitionSpec": {"partition": "FULL_TABLE_SNAPSHOT"}}),
        (
            {"eventGranularity": {"unit": "DAY"}},
            {"eventGranularity": {"unit": "DAY", "multiple": 1}},
        ),
    ],
    ids=["partition type", "default partition", "default multiple"],
)
def test_differences_that_the_server_ignores_do_not_tell_events_apart(
    tmp_path: Path, first: dict[str, Any], second: dict[str, Any]
):
    source = _source(tmp_path, PROFILE | first, PROFILE | second)

    list(source.get_workunits_internal())

    assert len(source.report.document_problems) == 1


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({}, {"timestampMillis": 2}),
        ({}, {"partitionSpec": PARTITION}),
        ({"partitionSpec": PARTITION}, {"partitionSpec": PARTITION | {"partition": "q"}}),
        ({}, {"messageId": "m"}),
        ({"messageId": "m"}, {"messageId": "n"}),
        ({}, {"eventGranularity": {"unit": "DAY"}}),
        ({"eventGranularity": {"unit": "DAY"}}, {"eventGranularity": {"unit": "HOUR"}}),
        (
            {"eventGranularity": {"unit": "DAY"}},
            {"eventGranularity": {"unit": "DAY", "multiple": 2}},
        ),
        ({}, {"dataset": {"platform": "postgres", "name": "u"}}),
        ({}, USAGE),
    ],
)
def test_events_that_the_server_keeps_apart_are_not_reported(
    tmp_path: Path, first: dict[str, Any], second: dict[str, Any]
):
    source = _source(tmp_path, PROFILE | first, PROFILE | second)

    assert len(list(source.get_workunits_internal())) == 2
    assert source.report.document_problems == []


def test_the_message_says_what_the_events_share(tmp_path: Path):
    event = PROFILE | {
        "partitionSpec": PARTITION,
        "messageId": "m",
        "eventGranularity": {"unit": "DAY", "multiple": 2},
    }
    source = _source(tmp_path, event, event, event)

    list(source.get_workunits_internal())

    assert source.report.document_problems == [
        f"3 datasetProfile events of {DATASET_URN} at timestampMillis 1, partition 'p', "
        "messageId 'm', eventGranularity 2 DAY"
    ]


def test_the_run_events_of_a_process_instance_count_too(tmp_path: Path):
    instance = {
        **{"kind": "DATA_PROCESS_INSTANCE", "id": "r", "name": "R"},
        "created": {"timestampMillis": 1},
        "parentTemplate": {"orchestrator": "o", "flowId": "f", "cluster": "PROD", "jobId": "j"},
        "runEvents": [{"status": "STARTED", "timestampMillis": 1}],
    }
    source = _source(tmp_path, instance, PROCESS_RUN | {"status": "COMPLETE"})

    list(source.get_workunits_internal())

    assert source.report.document_problems == [
        f"2 dataProcessInstanceRunEvent events of {RUN_URN} at timestampMillis 1"
    ]


def test_a_strict_run_fails_with_nothing_emitted(tmp_path: Path):
    source = _source(tmp_path, PROFILE, PROFILE, strict=True)
    emitted = []

    with pytest.raises(ConfigurationError, match="2 datasetProfile events"):
        for wu in source.get_workunits_internal():
            emitted.append(wu)

    assert emitted == []
