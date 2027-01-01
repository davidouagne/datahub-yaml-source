"""Version check: ingest the fixture into a live DataHub server, read it back.

Called by scripts/verify-datahub-version.sh against an isolated Docker GMS
(ADR-0007 §3; CONTEXT.md "Version check"). Exits 0 only if:

1. ingesting tests/integration/yaml_source/resources through `datahub-rest`
   in its default mode (`ASYNC_BATCH`, the one recipes get) reports no
   failure and no warning, source or sink, apart from the skips the Minimum
   server version table predicts;
2. every aspect the server accepted, read back from it, still contains what
   was sent -- the server may add values, never drop or change them. Async
   writes may land after the run: what doesn't match yet is read again every
   2 s, for at most 120 s (`read_back` and `catalog` in the package);
3. the receipt command (`python -m datahub_yaml_source.verify`), given the same
   source and sink, exits with 0.

The baseline is the MCPs this very run got accepted, recorded from the sink's
write callbacks, not a committed reference; an empty baseline, or one shorter
than what the sink wrote, fails the check. Skipped MCPs are never sent, so
they are never read back; their warnings are tolerated only for names the
Minimum server version table gates. The fixture covers the Deferred aspects
through the default sink: column `logicalParent` (#200) and structured
property assignments (#218).
Never run in CI.
"""

import argparse
import logging
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

import yaml
from datahub.ingestion.api.sink import WriteCallback

from datahub_yaml_source import verify
from datahub_yaml_source.catalog import DataHubCatalog
from datahub_yaml_source.read_back import read_back

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "tests" / "integration" / "yaml_source" / "resources"


def _relpath(path: Path) -> str:
    # The file source/sink misread a Windows drive letter as a URL scheme.
    return str(Path(path).resolve().relative_to(Path.cwd().resolve()))


class Baseline:
    """The MCPs the server accepted: the read-back baseline.

    Recorded from the sink's write callbacks, not its emitter: `datahub-rest`
    keeps one emitter per thread, and in its async modes every send happens in
    a worker thread. The pipeline hands each record to `write_record_async`
    from the main thread; the sink calls back `on_success` once the server
    accepted it, in every mode. A rejected record gets `on_failure` and stays
    out.
    """

    def __init__(self) -> None:
        self.accepted: list[Any] = []
        self._lock = threading.Lock()

    @classmethod
    def recording(cls, sink: Any) -> "Baseline":
        """A baseline that records every record `sink` writes from now on."""
        baseline = cls()
        write_record_async = sink.write_record_async

        def recording_write(record_envelope: Any, write_callback: Any) -> None:
            write_record_async(record_envelope, _RecordingCallback(write_callback, baseline))

        sink.write_record_async = recording_write
        return baseline

    def problems(self, records_written: int) -> list[str]:
        """Why this baseline can't be trusted: empty, or shorter than what the
        sink says it wrote (a send path the recorder didn't see)."""
        if not self.accepted:
            return ["baseline: no MCP recorded, nothing would be read back"]
        if len(self.accepted) < records_written:
            return [
                f"baseline: {len(self.accepted)} MCP recorded, but the sink wrote {records_written}"
            ]
        return []

    def accept(self, record: Any) -> None:
        """Record one MCP the server accepted (called from the sink's threads)."""
        with self._lock:
            self.accepted.append(record)


class _RecordingCallback(WriteCallback):
    """Passes every outcome on to the pipeline's callback, and records successes."""

    def __init__(self, callback: WriteCallback, baseline: Baseline) -> None:
        self._callback = callback
        self._baseline = baseline

    def on_success(self, record_envelope: Any, success_metadata: dict) -> None:
        self._baseline.accept(record_envelope.record)
        self._callback.on_success(record_envelope, success_metadata)

    def on_failure(
        self, record_envelope: Any, failure_exception: Exception, failure_metadata: dict
    ) -> None:
        self._callback.on_failure(record_envelope, failure_exception, failure_metadata)


class _SinkFailures(logging.Handler):
    """Collects the sink's write failures, every one of them.

    The datahub-rest sink hands each failed write to the pipeline's write
    callback, which logs it; `sink.get_report().failures` keeps only a sample
    (and, in `mode: SYNC`, nothing at all).
    """

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        failure = record.exc_info[1] if record.exc_info else None
        self.messages.append(f"{record.getMessage().strip()}: {failure}")


def _tolerated_skip(warning: Any) -> bool:
    """A skip warning for a name the Minimum server version table gates."""
    from datahub_yaml_source.minimum_server_version import (
        MINIMUM_SERVER_MINOR_BY_ASPECT,
        MINIMUM_SERVER_MINOR_BY_ENTITY,
        SKIP_WARNING_TITLE,
    )

    if getattr(warning, "title", None) != SKIP_WARNING_TITLE:
        return False
    gated = MINIMUM_SERVER_MINOR_BY_ENTITY.keys() | MINIMUM_SERVER_MINOR_BY_ASPECT.keys()
    names = [str(c).split(":", 1)[0] for c in getattr(warning, "context", None) or []]
    return bool(names) and all(name in gated for name in names)


def _recipe(server: str) -> dict[str, Any]:
    return {
        "source": {"type": "yaml", "config": {"path": _relpath(FIXTURE)}},
        # No mode: the sink's default, the one recipes get (ASYNC_BATCH
        # today). The check follows it if DataHub changes it (ADR-0007 §3).
        "sink": {"type": "datahub-rest", "config": {"server": server}},
    }


def receipt_problems(recipe: dict[str, Any]) -> list[str]:
    """Run the receipt command on `recipe`, which prints what it finds: it must exit with 0."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "recipe.yml"
        path.write_text(yaml.safe_dump(recipe), encoding="utf-8")
        code = verify.main(["-c", str(path)])
    return [] if code == 0 else [f"receipt: the command exited with {code}"]


def _ingest(recipe: dict[str, Any]) -> tuple[list[str], list[Any]]:
    """Run the real pipeline.

    Returns every unexpected report problem, and the MCPs the server accepted
    -- the read-back baseline.
    """
    from datahub.ingestion.run.pipeline import Pipeline

    sink_failures = _SinkFailures()
    callback_logger = logging.getLogger("datahub.ingestion.run.sink_callback")
    callback_logger.addHandler(sink_failures)
    try:
        pipeline = Pipeline.create(
            {"run_id": "version-check", **recipe},
            # No run summary: DataHub's reporter writes its own aspects through
            # the same sink, the first one before the Baseline is attached. The
            # check covers what this source emits, and the Baseline then matches
            # what the sink wrote exactly.
            report_to=None,
        )
        baseline = Baseline.recording(pipeline.sink)
        pipeline.run()
    finally:
        callback_logger.removeHandler(sink_failures)

    source_report = pipeline.source.get_report()
    sink_report = pipeline.sink.get_report()
    print(f"Sink mode {sink_report.mode.value}; {len(baseline.accepted)} MCPs accepted.")
    problems = [f"source failure: {f}" for f in source_report.failures]
    problems += [f"source warning: {w}" for w in source_report.warnings if not _tolerated_skip(w)]
    problems += [f"sink failure: {m}" for m in sink_failures.messages]
    problems += [f"sink failure: {f}" for f in sink_report.failures]
    problems += [f"sink warning: {w}" for w in sink_report.warnings]
    problems += baseline.problems(sink_report.total_records_written)
    return problems, baseline.accepted


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server", default="http://localhost:8080")
    args = parser.parse_args()

    from datahub.ingestion.graph.client import DatahubClientConfig, DataHubGraph

    graph = DataHubGraph(DatahubClientConfig(server=args.server))
    print(f"Server {graph.server_config.service_version} at {args.server}")

    recipe = _recipe(args.server)
    problems, sent = _ingest(recipe)
    problems += read_back(DataHubCatalog(graph), sent)
    print("\nReceipt command:", flush=True)
    problems += receipt_problems(recipe)

    if problems:
        print(f"\nVersion check FAILED: {len(problems)} problem(s)")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("\nVersion check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
