"""The live part of the Version check, without a server (ADR-0007 §3; issue #204).

Seams in scripts/version_check.py: `Baseline` (the MCPs the server accepted,
recorded from the sink's write callbacks) and `read_back` (waits until the
server shows what was sent, or times out).
"""

import sys
import threading
from pathlib import Path
from typing import Any

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.api.common import RecordEnvelope
from datahub.ingestion.api.sink import WriteCallback
from datahub.metadata.schema_classes import DatasetPropertiesClass, StatusClass

REPO_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from version_check import Baseline, read_back  # noqa: E402 -- needs scripts/ on sys.path


class _Callback(WriteCallback):
    """The pipeline's own callback: must still hear about every write."""

    def __init__(self) -> None:
        self.events: list[str] = []

    def on_success(self, record_envelope: RecordEnvelope, success_metadata: dict) -> None:
        self.events.append(f"success {record_envelope.record}")

    def on_failure(
        self, record_envelope: RecordEnvelope, failure_exception: Exception, failure_metadata: dict
    ) -> None:
        self.events.append(f"failure {record_envelope.record}")


class _Sink:
    """Stands in for datahub-rest in an async mode: answers from a worker thread."""

    def __init__(self) -> None:
        self.calls: list[tuple[RecordEnvelope, WriteCallback]] = []

    def write_record_async(self, record_envelope: RecordEnvelope, write_callback: Any) -> None:
        self.calls.append((record_envelope, write_callback))

    def answer(self, accepted: bool) -> None:
        def run() -> None:
            for envelope, callback in self.calls:
                if accepted:
                    callback.on_success(envelope, {})
                else:
                    callback.on_failure(envelope, Exception("422"), {})

        worker = threading.Thread(target=run)
        worker.start()
        worker.join()


def _write(sink: _Sink, *records: str) -> _Callback:
    callback = _Callback()
    for record in records:
        sink.write_record_async(RecordEnvelope(record, metadata={}), callback)
    return callback


def test_a_record_the_server_accepts_enters_the_baseline():
    sink = _Sink()
    baseline = Baseline.recording(sink)
    callback = _write(sink, "mcp-1", "mcp-2")

    sink.answer(accepted=True)

    assert baseline.accepted == ["mcp-1", "mcp-2"]
    assert callback.events == ["success mcp-1", "success mcp-2"]


def test_a_record_the_server_rejects_stays_out_of_the_baseline():
    sink = _Sink()
    baseline = Baseline.recording(sink)
    callback = _write(sink, "mcp-1")

    sink.answer(accepted=False)

    assert baseline.accepted == []
    assert callback.events == ["failure mcp-1"]


def test_an_empty_baseline_is_a_problem():
    # A send path that escapes the recorder must not let the read-back pass vacuously.
    assert Baseline().problems(records_written=0) == [
        "baseline: no MCP recorded, nothing would be read back"
    ]


def test_a_baseline_shorter_than_what_the_sink_wrote_is_a_problem():
    sink = _Sink()
    baseline = Baseline.recording(sink)
    _write(sink, "mcp-1")
    sink.answer(accepted=True)

    assert baseline.problems(records_written=3) == [
        "baseline: 1 MCP recorded, but the sink wrote 3"
    ]
    assert baseline.problems(records_written=1) == []


PATIENT = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.patient,PROD)"
ENCOUNTER = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.encounter,PROD)"
PATIENT_PROPERTIES = MetadataChangeProposalWrapper(
    entityUrn=PATIENT, aspect=DatasetPropertiesClass(name="patient")
)
ENCOUNTER_STATUS = MetadataChangeProposalWrapper(
    entityUrn=ENCOUNTER, aspect=StatusClass(removed=False)
)


class _Server:
    """Stands in for DataHubGraph: each aspect visible from a given read on."""

    def __init__(self, visible_from: dict[str, int], sent: list[MetadataChangeProposalWrapper]):
        self.visible_from = visible_from  # URN -> number of the first read that sees it
        self.aspects = {mcp.entityUrn: mcp.aspect for mcp in sent}
        self.reads: list[str] = []

    def get_aspect(self, urn: str, aspect_type: type) -> Any:
        self.reads.append(urn)
        if self.reads.count(urn) < self.visible_from.get(urn, 1):
            return None
        return self.aspects[urn]


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _read_back(server: _Server, sent: list, clock: _Clock, timeout: float = 120) -> list[str]:
    return read_back(server, sent, timeout=timeout, clock=clock, sleep=clock.sleep)


def test_an_aspect_not_yet_visible_is_read_again_until_it_is():
    sent = [PATIENT_PROPERTIES]
    server = _Server({PATIENT: 3}, sent)
    clock = _Clock()

    assert _read_back(server, sent, clock) == []
    assert server.reads == [PATIENT, PATIENT, PATIENT]
    assert clock.now == 4.0


def test_a_confirmed_aspect_is_not_read_again():
    sent = [PATIENT_PROPERTIES, ENCOUNTER_STATUS]
    server = _Server({ENCOUNTER: 2}, sent)
    clock = _Clock()

    assert _read_back(server, sent, clock) == []
    assert server.reads == [ENCOUNTER, PATIENT, ENCOUNTER]


def test_on_timeout_the_differences_of_the_last_round_are_reported():
    sent = [PATIENT_PROPERTIES, ENCOUNTER_STATUS]
    server = _Server({PATIENT: 1000}, sent)
    clock = _Clock()

    diffs = _read_back(server, sent, clock, timeout=10)

    assert diffs == [f"{PATIENT} datasetProperties: aspect missing"]
    assert clock.now <= 10
