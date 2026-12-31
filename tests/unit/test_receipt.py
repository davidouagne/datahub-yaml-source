"""One verdict for each aspect sent (#301, REQ-602, 603 and 609). Seam: `issue_receipt`."""

from typing import Any

import pytest
from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.metadata.schema_classes import (
    DatasetPropertiesClass,
    OperationClass,
    PartitionSpecClass,
    StatusClass,
)
from in_memory_catalog import InMemoryCatalog

from datahub_yaml_source.receipt import CheckedAspect, Verdict, issue_receipt

PATIENT = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.patient,PROD)"
ENCOUNTER = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.encounter,PROD)"
PROPERTIES = DatasetPropertiesClass(name="patient", description="Patients")


def _sent(urn: str, aspect: DatasetPropertiesClass | StatusClass | OperationClass):
    return MetadataChangeProposalWrapper(entityUrn=urn, aspect=aspect)


def test_each_aspect_gets_one_verdict():
    trimmed = DatasetPropertiesClass(name="patient")
    server = InMemoryCatalog({PATIENT: [trimmed], ENCOUNTER: [StatusClass(removed=False)]})
    sent = [
        _sent(PATIENT, PROPERTIES),
        _sent(PATIENT, StatusClass(removed=False)),
        _sent(ENCOUNTER, StatusClass(removed=False)),
    ]

    receipt = issue_receipt(server, sent, timeout=0)

    assert receipt.aspects == [
        CheckedAspect(ENCOUNTER, "status", Verdict.CONFIRMED, []),
        CheckedAspect(PATIENT, "datasetProperties", Verdict.ALTERED, ["/description: missing"]),
        CheckedAspect(PATIENT, "status", Verdict.MISSING, []),
    ]
    assert not receipt.all_confirmed


def test_an_aspect_that_appears_late_is_confirmed():
    server = InMemoryCatalog({PATIENT: [None, DatasetPropertiesClass(name="old"), PROPERTIES]})

    receipt = issue_receipt(server, [_sent(PATIENT, PROPERTIES)], timeout=120)

    assert receipt.aspects == [CheckedAspect(PATIENT, "datasetProperties", Verdict.CONFIRMED, [])]
    assert receipt.all_confirmed
    assert server.now == 4.0


def test_a_read_that_fails_gives_no_receipt():
    with pytest.raises(ConnectionError, match="server down"):
        issue_receipt(InMemoryCatalog(failing={"read"}), [_sent(PATIENT, PROPERTIES)], timeout=0)


def _operation(timestamp: int, rows: int, partition: str | None = None) -> OperationClass:
    return OperationClass(
        timestampMillis=timestamp,
        operationType="INSERT",
        lastUpdatedTimestamp=timestamp,
        numAffectedRows=rows,
        partitionSpec=PartitionSpecClass(partition=partition) if partition else None,
    )


def test_only_the_latest_event_is_checked():
    events = [_operation(2, rows=20), _operation(1, rows=10), _operation(0, rows=5)]
    server = InMemoryCatalog({PATIENT: [events[0]]})

    receipt = issue_receipt(server, [_sent(PATIENT, e) for e in events], timeout=0)

    assert receipt.aspects == [CheckedAspect(PATIENT, "operation", Verdict.CONFIRMED, [])]
    assert receipt.not_checked == [f"{PATIENT} operation: 2 other events"]
    assert receipt.all_confirmed


@pytest.mark.parametrize("shown", [0, 1])
def test_any_of_the_events_of_the_latest_time_confirms_the_aspect(shown: int):
    # The server keeps both, since their partitions differ, and may show either one.
    events = [_operation(1, rows=10, partition="a"), _operation(1, rows=20, partition="b")]
    server = InMemoryCatalog({PATIENT: [events[shown]]})

    receipt = issue_receipt(server, [_sent(PATIENT, e) for e in events], timeout=0)

    assert receipt.all_confirmed
    assert receipt.not_checked == [f"{PATIENT} operation: 1 other event"]


def test_an_event_that_the_server_overwrote_does_not_confirm_the_aspect():
    events = [_operation(1, rows=10), _operation(1, rows=20)]
    server = InMemoryCatalog({PATIENT: [events[0]]})

    receipt = issue_receipt(server, [_sent(PATIENT, e) for e in events], timeout=0)

    assert receipt.aspects == [
        CheckedAspect(
            PATIENT, "operation", Verdict.ALTERED, ["/numAffectedRows: sent 20, read back 10"]
        )
    ]


@pytest.mark.parametrize("other", [1, 3], ids=["older", "newer"])
def test_an_event_of_another_time_says_nothing_of_the_one_sent(other: int):
    # Such as one of a profiler, or one that has left the files since.
    sent = _operation(2, rows=20)

    lost = issue_receipt(
        InMemoryCatalog({PATIENT: [_operation(other, rows=10)]}), [_sent(PATIENT, sent)], timeout=0
    )
    kept = issue_receipt(
        InMemoryCatalog({PATIENT: [[_operation(other, rows=10), sent]]}),
        [_sent(PATIENT, sent)],
        timeout=0,
    )

    assert lost.aspects == [CheckedAspect(PATIENT, "operation", Verdict.MISSING, [])]
    assert kept.all_confirmed


def test_an_aspect_is_read_again_even_if_reading_them_all_takes_longer_than_the_timeout():
    class SlowCatalog(InMemoryCatalog):
        def read(self, *arguments: Any, **options: Any) -> Any:
            self.now += 50
            return super().read(*arguments, **options)

    server = SlowCatalog({ENCOUNTER: [None, PROPERTIES], PATIENT: [PROPERTIES]})
    sent = [_sent(urn, PROPERTIES) for urn in (ENCOUNTER, PATIENT)]

    assert issue_receipt(server, sent, timeout=60).all_confirmed
