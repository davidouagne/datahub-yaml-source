"""Compiling the same files gives the same work units (#298, REQ-502 and VLD-004).
Seam: `load_repository` then `compile_documents`, compared as serialized MCPs.

Run as a script, it prints what the fixture compiles to: the hash seed of a process is set
when it starts.
"""

import datetime
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from datahub.sdk._attribution import KnownAttribution, change_default_attribution
from generated_documents import InMemoryFiles

from datahub_yaml_source.compiling import compile_documents
from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.path_entries import LocalPathEntry, PathEntry
from datahub_yaml_source.yaml_source_report import YamlSourceReport

FIXTURES = Path(__file__).parents[1] / "integration" / "yaml_source" / "resources"

# One Document problem of each sort that needs other documents to be found, or an order.
PROBLEMS = {
    "tag.yml": "kind: TAG\nname: t\nowners: [{owner: a}]\nunknown: 1\n",
    "product.yml": "kind: DATA_PRODUCT\nid: p\nname: P\ntags: [gone, t]\ndomains: gone\n",
    "cycle-a.yml": "kind: DOMAIN\nid: a\nname: A\nparentDomain: b\n",
    "cycle-b.yml": "kind: DOMAIN\nid: b\nname: B\nparentDomain: a\n",
    "child.yml": (
        "kind: DATASET\nplatform: postgres\nname: child\nlogicalParent: {platform: l, name: m}\n"
        "structuredProperties: {typed: text}\n"
        "schema: {fields: [{fieldPath: x, type: string, logicalParent: gone}]}\n"
    ),
    "parent.yml": (
        "kind: DATASET\nplatform: l\nname: m\nschema: {fields: [{fieldPath: x, type: string}]}\n"
    ),
    "property.yml": (
        "kind: STRUCTURED_PROPERTY\nqualifiedName: typed\nvalueType: number\n"
        "entityTypes: [dataset]\n"
    ),
}


def _compile(entry: PathEntry) -> tuple[list[str], list[str]]:
    """The serialized MCPs and the Document problems, both in order."""
    report = YamlSourceReport()
    repository = load_repository([entry], report.record_loading_finding)
    mcps = [
        json.dumps(workunit.metadata.to_obj())
        for workunit in compile_documents(repository, None, report)
    ]
    return mcps, report.document_problems


def _compile_in_a_process(hash_seed: str) -> list[str]:
    process = subprocess.run(
        [sys.executable, __file__],
        env={**os.environ, "PYTHONHASHSEED": hash_seed},
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == 0, process.stderr
    return json.loads(process.stdout)


def test_two_runs_give_the_same_work_units_in_the_same_order():
    first, second = (_compile_in_a_process(seed) for seed in ("1", "2"))

    assert first
    assert first == second


class _RealDatetimes(type):
    """So that the shifted class below still recognizes the datetimes made before it."""

    def __instancecheck__(cls, instance: object) -> bool:
        return isinstance(instance, _DATETIME)


_DATETIME = datetime.datetime


class _ShiftedDatetime(_DATETIME, metaclass=_RealDatetimes):
    @classmethod
    def now(cls, tz: datetime.tzinfo | None = None) -> datetime.datetime:
        return _DATETIME(2001, 1, 1, tzinfo=tz)

    @classmethod
    def utcnow(cls) -> datetime.datetime:
        return _DATETIME(2001, 1, 1)


def test_the_clock_changes_nothing(monkeypatch: pytest.MonkeyPatch):
    # The SDK reads it for some defaults: what counts is that none reaches the output.
    expected = _compile(LocalPathEntry(str(FIXTURES)))

    monkeypatch.setattr(time, "time", lambda: 978307200.0)
    for name, module in list(sys.modules.items()):
        ours = name.partition(".")[0] in ("datahub", "datahub_yaml_source")
        if ours and vars(module).get("datetime") is _DATETIME:
            monkeypatch.setattr(module, "datetime", _ShiftedDatetime)
    monkeypatch.setattr(datetime, "datetime", _ShiftedDatetime)

    assert _compile(LocalPathEntry(str(FIXTURES))) == expected


def test_compiling_gives_the_same_inside_and_outside_a_pipeline():
    # The SDK puts a description elsewhere, among others, unless a pipeline is running.
    outside = _compile(LocalPathEntry(str(FIXTURES)))

    with change_default_attribution(KnownAttribution.INGESTION):
        inside = _compile(LocalPathEntry(str(FIXTURES)))

    assert outside == inside


def _fixture_files() -> list[tuple[str, bytes]]:
    return [(str(path), path.read_bytes()) for path in sorted(FIXTURES.rglob("*.yml"))]


def _in_other_orders(files: list[tuple[str, bytes]]) -> list[list[tuple[str, bytes]]]:
    shuffled = [random.Random(seed).sample(files, len(files)) for seed in range(5)]
    return [files[::-1], *shuffled]


def test_the_order_of_the_files_changes_no_work_unit_and_no_problem():
    files = _fixture_files() + [(name, text.encode()) for name, text in PROBLEMS.items()]
    mcps, problems = _compile(InMemoryFiles(files))
    assert len(problems) >= 5

    for other_order in _in_other_orders(files):
        other_mcps, other_problems = _compile(InMemoryFiles(other_order))

        # Documents of one kind are emitted as they are read: the same work units, moved.
        assert sorted(other_mcps) == sorted(mcps)
        assert sorted(other_problems) == sorted(problems)


def test_the_order_of_the_files_only_chooses_between_reported_duplicates():
    files = [
        (f"{name}.yml", f"kind: TAG\nname: t\ndescription: {name}\n".encode()) for name in "ab"
    ]

    (mcps, problems), (other_mcps, other_problems) = (
        _compile(InMemoryFiles(order)) for order in (files, files[::-1])
    )

    assert other_mcps != mcps
    assert sorted(other_mcps) == sorted(mcps)
    assert problems == other_problems == ["TAG 't' (urn:li:tag:t) is declared by 2 documents"]


def _print_the_fixture_compiled_without_network() -> None:
    reached: list[str] = []

    def refuse_the_network(event: str, _args: tuple[Any, ...]) -> None:
        if event in ("socket.connect", "socket.getaddrinfo"):
            reached.append(event)
            raise RuntimeError(event)

    sys.addaudithook(refuse_the_network)
    mcps, _ = _compile(LocalPathEntry(str(FIXTURES)))
    if reached:  # Compiling turns an error in a builder into a Document problem.
        sys.exit(f"compiling reached the network: {reached}")
    print(json.dumps(mcps))


if __name__ == "__main__":
    _print_the_fixture_compiled_without_network()
