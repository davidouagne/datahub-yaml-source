"""Read aspects back from a server, and compare them with what was sent (ADR-0010).

The server may add values, never drop or change them. An aspect it accepted
may not be readable at once: what doesn't match yet is read again.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.metadata.schema_classes import ASPECT_NAME_MAP, _Aspect

if TYPE_CHECKING:
    from datahub.ingestion.graph.client import DataHubGraph

# Seconds between two rounds of reads, and how long the server may take to
# show what it accepted: async writes may still be processed after the run.
READ_BACK_INTERVAL = 2.0
READ_BACK_TIMEOUT = 120.0


def containment_diffs(sent: object, read_back: object, path: str = "") -> list[str]:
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
    return [] if sent == read_back else [f"{path or '/'}: sent {sent!r}, read back {read_back!r}"]


def _pointer_parts(path: str) -> list[str]:
    """A JSON Pointer's reference tokens, escapes decoded (RFC 6901)."""
    return [part.replace("~1", "/").replace("~0", "~") for part in path.split("/")[1:]]


def _step(node: object, part: str) -> object:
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


def patch_diffs(ops: Iterable[dict[str, Any]], read_back: object) -> list[str]:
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


def read_back(
    graph: DataHubGraph,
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


def _read_back_checks(graph: DataHubGraph, mcps: list[Any]) -> dict[str, Callable[[], list[str]]]:
    """One check per aspect and patch sent, in a stable order: each reads it back
    and returns its differences."""
    latest: dict[tuple[str, str], Any] = {}
    patches: list[Any] = []
    for mcp in mcps:
        if not isinstance(mcp, MetadataChangeProposalWrapper):
            patches.append(mcp)
            continue
        # Optional in the client's types, always set on what a source emits.
        assert mcp.entityUrn is not None and mcp.aspectName is not None
        key = (mcp.entityUrn, mcp.aspectName)
        aspect: Any = mcp.aspect
        if aspect.ASPECT_TYPE == "timeseries":
            kept = latest.get(key)
            if kept is not None and kept.timestampMillis > aspect.timestampMillis:
                continue
        latest[key] = aspect  # last UPSERT of a versioned aspect wins

    def aspect_check(urn: str, aspect_name: str, aspect: _Aspect) -> Callable[[], list[str]]:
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

    def patch_check(urn: str, aspect_name: str, patch: bytes) -> Callable[[], list[str]]:
        def check() -> list[str]:
            read = graph.get_aspect(urn, ASPECT_NAME_MAP[aspect_name])
            ops = json.loads(patch)
            found = patch_diffs(ops, read.to_obj() if read is not None else None)
            return [f"{urn} {aspect_name} (PATCH): {d}" for d in found]

        return check

    checks = {
        f"{urn} {name}": aspect_check(urn, name, aspect)
        for (urn, name), aspect in sorted(latest.items())
    }
    for i, mcp in enumerate(patches):
        checks[f"{mcp.entityUrn} {mcp.aspectName} (PATCH {i})"] = patch_check(
            mcp.entityUrn, mcp.aspectName, mcp.aspect.value
        )
    return checks
