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
   2 s, for at most 120 s.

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
import json
import logging
import sys
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from datahub.ingestion.api.sink import WriteCallback

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "tests" / "integration" / "yaml_source" / "resources"


# --- verdict logic (unit-tested in tests/unit/test_version_check.py) --------


def containment_diffs(sent: Any, read_back: Any, path: str = "") -> list[str]:
    """Where `read_back` does not contain everything in `sent`.

    Dicts: every sent key must be present and contained. Lists: every sent
    element must be contained in some read-back element, in any order.
    Scalars: equal. Values only present in `read_back` are allowed.
    """
    if read_back is None and path == "":
        return ["aspect missing"]
    if isinstance(sent, dict):
        if not isinstance(read_back, dict):
            return [f"{path or '/'}: sent an object, read back {read_back!r}"]
        diffs: list[str] = []
        for key, value in sent.items():
            if key not in read_back:
                diffs.append(f"{path}/{key}: missing")
            else:
                diffs.extend(containment_diffs(value, read_back[key], f"{path}/{key}"))
        return diffs
    if isinstance(sent, list):
        if not isinstance(read_back, list):
            return [f"{path or '/'}: sent a list, read back {read_back!r}"]
        return [
            f"{path}/{i}: no matching element"
            for i, element in enumerate(sent)
            if not any(containment_diffs(element, other, "/") == [] for other in read_back)
        ]
    if sent != read_back:
        return [f"{path or '/'}: sent {sent!r}, read back {read_back!r}"]
    return []


def _pointer_parts(path: str) -> list[str]:
    """A JSON Pointer's reference tokens, escapes decoded (RFC 6901)."""
    return [part.replace("~1", "/").replace("~0", "~") for part in path.split("/")[1:]]


def _step(node: Any, part: str) -> Any:
    """One pointer step; None when it leads nowhere.

    DataHub patch builders key array elements by an identifying value (e.g.
    `/tags/urn:li:tag:pii`), so in a list a non-index token selects the
    element holding that value.
    """
    if isinstance(node, dict):
        return node.get(part)
    if isinstance(node, list):
        if part.isdigit():
            return node[int(part)] if int(part) < len(node) else None
        for element in node:
            if element == part or (isinstance(element, dict) and part in element.values()):
                return element
    return None


def patch_diffs(ops: Iterable[dict[str, Any]], read_back: Any) -> list[str]:
    """Where the state read back does not reflect a JSON Patch's `add` ops."""
    if read_back is None:
        return ["aspect missing"]
    diffs: list[str] = []
    for op in ops:
        if op.get("op") != "add":
            continue
        node = read_back
        for part in _pointer_parts(op["path"]):
            node = _step(node, part)
            if node is None:
                break
        if node is None:
            diffs.append(f"{op['path']}: missing")
        else:
            diffs.extend(containment_diffs(op["value"], node, op["path"]))
    return diffs


# --- live run ----------------------------------------------------------------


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


def _ingest(server: str) -> tuple[list[str], list[Any]]:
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
            {
                "run_id": "version-check",
                "source": {"type": "yaml", "config": {"path": _relpath(FIXTURE)}},
                # No mode: the sink's default, the one recipes get (ASYNC_BATCH
                # today). The check follows it if DataHub changes it (ADR-0007 §3).
                "sink": {"type": "datahub-rest", "config": {"server": server}},
            },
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


# Seconds between two rounds of reads, and how long the server may take to
# show what it accepted: async writes may still be processed after the run.
READ_BACK_INTERVAL = 2.0
READ_BACK_TIMEOUT = 120.0


def read_back(
    graph: Any,
    mcps: list[Any],
    *,
    timeout: float = READ_BACK_TIMEOUT,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str]:
    """Where the server doesn't contain what `mcps` sent.

    Reads every aspect and patch back; those that don't match yet are read
    again every `READ_BACK_INTERVAL` seconds, until all match or `timeout` runs
    out. Returns the differences of the last round: empty when all match.
    """
    checks = _read_back_checks(graph, mcps)
    print(f"Read back {len(checks)} aspects and patches.")
    start = clock()
    while True:
        diffs = {label: check() for label, check in checks.items()}
        checks = {label: checks[label] for label, found in diffs.items() if found}
        if not checks:
            return []
        if clock() - start + READ_BACK_INTERVAL > timeout:
            return [d for found in diffs.values() for d in found]
        sleep(READ_BACK_INTERVAL)


def _read_back_checks(graph: Any, mcps: list[Any]) -> dict[str, Callable[[], list[str]]]:
    """One check per aspect and patch sent, in a stable order: each reads it back
    and returns its differences."""
    from datahub.emitter.mcp import MetadataChangeProposalWrapper
    from datahub.metadata.schema_classes import ASPECT_NAME_MAP

    latest: dict[tuple[str, str], Any] = {}
    patches: list[Any] = []
    for mcp in mcps:
        if not isinstance(mcp, MetadataChangeProposalWrapper):
            patches.append(mcp)
            continue
        key = (mcp.entityUrn, mcp.aspectName)
        aspect = mcp.aspect
        if aspect.ASPECT_TYPE == "timeseries":
            kept = latest.get(key)
            if kept is not None and kept.timestampMillis > aspect.timestampMillis:
                continue
        latest[key] = aspect  # last UPSERT of a versioned aspect wins

    def aspect_check(urn: str, aspect_name: str, aspect: Any) -> Callable[[], list[str]]:
        def check() -> list[str]:
            cls = type(aspect)
            if aspect.ASPECT_TYPE == "timeseries":
                read = graph.get_latest_timeseries_value(
                    entity_urn=urn, aspect_type=cls, filter_criteria_map={}
                )
            else:
                read = graph.get_aspect(urn, cls)
            found = containment_diffs(aspect.to_obj(), read.to_obj() if read is not None else None)
            return [f"{urn} {aspect_name}: {d}" for d in found]

        return check

    def patch_check(mcp: Any) -> Callable[[], list[str]]:
        def check() -> list[str]:
            read = graph.get_aspect(mcp.entityUrn, ASPECT_NAME_MAP[mcp.aspectName])
            ops = json.loads(mcp.aspect.value)
            found = patch_diffs(ops, read.to_obj() if read is not None else None)
            return [f"{mcp.entityUrn} {mcp.aspectName} (PATCH): {d}" for d in found]

        return check

    checks = {
        f"{urn} {name}": aspect_check(urn, name, aspect)
        for (urn, name), aspect in sorted(latest.items())
    }
    for i, mcp in enumerate(patches):
        checks[f"{mcp.entityUrn} {mcp.aspectName} (PATCH {i})"] = patch_check(mcp)
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server", default="http://localhost:8080")
    args = parser.parse_args()

    from datahub.ingestion.graph.client import DatahubClientConfig, DataHubGraph

    graph = DataHubGraph(DatahubClientConfig(server=args.server))
    print(f"Server {graph.server_config.service_version} at {args.server}")

    problems, sent = _ingest(args.server)
    problems += read_back(graph, sent)

    if problems:
        print(f"\nVersion check FAILED: {len(problems)} problem(s)")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("\nVersion check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
