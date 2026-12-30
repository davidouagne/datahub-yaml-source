"""The live part of the Version check, without a server (ADR-0007 §3; issue #204).

Seam in scripts/version_check.py: `Baseline` (the MCPs the server accepted,
recorded from the sink's write callbacks). The read-back is tested in
test_read_back.py.
"""

import sys
import threading
from pathlib import Path
from typing import Any

from datahub.ingestion.api.common import RecordEnvelope
from datahub.ingestion.api.sink import WriteCallback

REPO_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from version_check import Baseline  # noqa: E402 -- needs scripts/ on sys.path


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
