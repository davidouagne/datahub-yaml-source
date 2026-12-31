"""Read aspects back from a server, and compare them with what was sent (ADR-0010).

The server may add values, never drop or change them. An aspect it accepted
may not be readable at once: what doesn't match yet is read again.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any, NamedTuple

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.metadata.schema_classes import ASPECT_NAME_MAP, _Aspect

from datahub_yaml_source.catalog import Catalog, Expectation
from datahub_yaml_source.duplicate_events import EventIdentity

# Seconds the server may take to show what it accepted: async writes may still be
# processed after the run.
READ_BACK_TIMEOUT = 120.0

ASPECT_MISSING = "aspect missing"
"""The only difference of an aspect that the server doesn't show."""


# What names an element of a list, in the aspects of DataHub: the first one it has.
_NAMING_KEYS = (
    *("fieldPath", "urn", "tag", "owner", "propertyUrn", "dataset", "destinationUrn"),
    *("url", "user", "alias", "id", "name"),
)


def containment_diffs(sent: object, read_back: object, path: str = "") -> list[str]:
    """Where `read_back` does not contain everything in `sent`.

    Dicts: every sent key must be present and contained. An empty list may be left out: a
    run or the server does it, and nothing is lost. Lists: every sent element must be
    contained in some read-back element, in any order. Scalars: equal. Values only
    present in `read_back` are allowed.
    """
    if read_back is None and path == "":
        return [ASPECT_MISSING]
    if isinstance(sent, dict):
        if not isinstance(read_back, dict):
            return [f"{path or '/'}: sent an object, read back {read_back!r}"]
        diffs: list[str] = []
        for key, value in sent.items():
            if key in read_back:
                diffs.extend(containment_diffs(value, read_back[key], f"{path}/{key}"))
            elif value != []:
                diffs.append(f"{path}/{key}: missing")
        return diffs
    if isinstance(sent, list):
        if not isinstance(read_back, list):
            return [f"{path or '/'}: sent a list, read back {read_back!r}"]
        return [
            difference
            for i, element in enumerate(sent)
            if not any(containment_diffs(element, other, "/") == [] for other in read_back)
            for difference in _element_diffs(element, read_back, f"{path}/{i}")
        ]
    return [] if sent == read_back else [f"{path or '/'}: sent {sent!r}, read back {read_back!r}"]


def _element_diffs(sent: object, read_back: list[Any], path: str) -> list[str]:
    """What an element of a list lacks, if exactly one element read back has its name."""
    if isinstance(sent, dict):
        key = next((key for key in _NAMING_KEYS if key in sent), None)
        same = [
            other
            for other in read_back
            if key is not None and isinstance(other, dict) and other.get(key) == sent[key]
        ]
        if len(same) == 1:
            return containment_diffs(sent, same[0], path)
    return [f"{path}: no matching element"]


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
        return [ASPECT_MISSING]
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
    catalog: Catalog, mcps: list[Any], *, timeout: float = READ_BACK_TIMEOUT
) -> list[str]:
    """Where the server doesn't contain what `mcps` sent.

    Reads every aspect and patch back; those that don't match yet are read
    again, until all match or `timeout` runs out. Returns the differences of the
    last round: empty when all match. Raises what a failed read raises.
    """
    expected = expect(mcps)
    print(f"Read back {len(expected.labels)} aspects and patches.")
    outcome = catalog.read_until_confirmed(expected.labels, timeout)
    if outcome.error is not None:
        raise outcome.error
    return [
        f"{expectation.urn} {expected.labels[expectation]}: {difference}"
        for expectation, differences in outcome.unconfirmed.items()
        for difference in differences
    ]


class Expected(NamedTuple):
    """What the server must show of the aspects and patches sent."""

    labels: dict[Expectation[Any], str]
    """How a message names what each expectation is about, next to its URN; in a stable order."""
    other_events: dict[tuple[str, str], int]
    """By URN and aspect name, how many timeseries events have no expectation: only the
    latest one of an aspect is read."""


def expect(mcps: Iterable[Any]) -> Expected:
    versioned: dict[tuple[str, str], _Aspect] = {}
    events: dict[tuple[str, str], dict[EventIdentity, _Aspect]] = {}
    patches: list[Any] = []
    for mcp in mcps:
        if not isinstance(mcp, MetadataChangeProposalWrapper):
            patches.append(mcp)
            continue
        # Optional in the client's types, always set on what a source emits.
        assert mcp.entityUrn is not None and mcp.aspectName is not None and mcp.aspect is not None
        key = (mcp.entityUrn, mcp.aspectName)
        # The last one sent wins, for a versioned aspect and for events of one identity.
        if mcp.aspect.ASPECT_TYPE == "timeseries":
            events.setdefault(key, {})[EventIdentity.of(mcp)] = mcp.aspect
        else:
            versioned[key] = mcp.aspect

    expectations = {key: _aspect_kept(key[0], aspect) for key, aspect in versioned.items()}
    other_events = {}
    for key, kept in events.items():
        latest = max(identity.timestamp_millis for identity in kept)
        expectations[key] = _latest_event_kept(
            key[0], [e for identity, e in kept.items() if identity.timestamp_millis == latest]
        )
        if len(kept) > 1:
            other_events[key] = len(kept) - 1
    labels = {expectations[key]: key[1] for key in sorted(expectations)}
    for mcp in patches:
        patch = _patch_kept(mcp.entityUrn, mcp.aspectName, mcp.aspect.value)
        labels[patch] = f"{mcp.aspectName} (PATCH)"
    return Expected(labels, other_events)


def _aspect_differences(sent: _Aspect, read: _Aspect | None) -> list[str]:
    return containment_diffs(sent.to_obj(), read.to_obj() if read is not None else None)


def _aspect_kept(urn: str, sent: _Aspect) -> Expectation[Any]:
    return Expectation(urn, type(sent), lambda read: _aspect_differences(sent, read))


def _latest_event_kept(urn: str, sent: list[Any]) -> Expectation[Any]:
    """`sent`: the events of the latest time. The server keeps them all, and may show any."""

    def differences(read: _Aspect | None) -> list[str]:
        found = [_aspect_differences(event, read) for event in sent]
        return [] if [] in found else found[-1]

    return Expectation(urn, type(sent[-1]), differences, sent[-1].timestampMillis)


def _patch_kept(urn: str, aspect_name: str, patch: bytes) -> Expectation[Any]:
    def differences(read: _Aspect | None) -> list[str]:
        return patch_diffs(json.loads(patch), read.to_obj() if read is not None else None)

    return Expectation(urn, ASPECT_NAME_MAP[aspect_name], differences)
