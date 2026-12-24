"""The comparison Windows uses for the golden tests. It runs on every platform, so CI covers it."""

import difflib
import json
import os
from pathlib import Path
from typing import Any

import pytest
from datahub.ingestion.sink.file import write_metadata_file
from golden_files import check_golden_file

GOLDEN_FILES = sorted(Path(__file__).parent.glob("*_golden.json"))


def _record(urn: str, value: str, *, aspect: str = "tagProperties", seen: int = 1) -> dict:
    return {
        "entityType": "tag",
        "entityUrn": f"urn:li:tag:{urn}",
        "changeType": "UPSERT",
        "aspectName": aspect,
        "aspect": {"json": {"name": value}},
        "systemMetadata": {"lastObserved": seen, "runId": "test"},
    }


def _write(path: Path, records: list[dict[str, Any]]) -> Path:
    write_metadata_file(Path(os.path.relpath(path)), records)
    return path


def _read(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def check(tmp_path):
    """Check `output` against `golden`, both given as records; return the golden file."""

    def _check(output: list[dict], golden: list[dict], *, update: bool = False) -> Path:
        golden_path = _write(tmp_path / "golden.json", golden)
        check_golden_file(_write(tmp_path / "output.json", output), golden_path, update=update)
        return golden_path

    return _check


def test_run_metadata_and_order_of_entities_are_ignored(check):
    check(
        output=[_record("b", "B", seen=2), _record("a", "A", seen=2)],
        golden=[_record("a", "A"), _record("b", "B")],
    )


@pytest.mark.parametrize(
    "output",
    [
        pytest.param([_record("a", "A"), _record("b", "new")], id="changed"),
        pytest.param([_record("a", "A")], id="missing"),
        pytest.param([_record("a", "A"), _record("b", "B"), _record("c", "C")], id="added"),
    ],
)
def test_a_difference_fails_and_leaves_the_golden_file_alone(check, tmp_path, output):
    golden = [_record("a", "A"), _record("b", "B")]
    with pytest.raises(pytest.fail.Exception, match="--update-golden-files"):
        check(output, golden)
    assert _read(tmp_path / "golden.json") == golden


def test_order_matters_between_records_of_the_same_aspect(check):
    """A release run writes `versionProperties` several times; the last one wins."""
    with pytest.raises(pytest.fail.Exception):
        check(
            output=[_record("a", "2"), _record("a", "1")],
            golden=[_record("a", "1"), _record("a", "2")],
        )


def test_update_touches_only_the_records_that_differ(check):
    a, b, c, d = (_record(name, name.upper()) for name in "abcd")
    # The output has its own order and newer run metadata, as a real run does.
    changed = _record("b", "new", seen=2)
    added = _record("a", "note", aspect="deprecation", seen=2)
    output = [_record("d", "D", seen=2), added, changed, _record("a", "A", seen=2)]

    golden_path = check(output, [a, b, c, d], update=True)

    assert _read(golden_path) == [a, added, changed, d]


def test_update_adds_a_new_entity(check):
    a, new = _record("a", "A"), _record("new", "N", seen=2)
    assert _read(check([new, a], [a], update=True)) == [a, new]


@pytest.mark.parametrize("values", ["23", "0123", "1x23", "13", "321", "x", "1234"])
def test_update_keeps_the_order_of_records_of_the_same_aspect(check, values):
    golden = [_record("a", v) for v in "123"]
    golden.insert(1, _record("b", "B"))
    output = [_record("b", "B", seen=2), *(_record("a", v, seen=2) for v in values)]

    updated = _read(check(output, golden, update=True))

    assert [r["aspect"]["json"]["name"] for r in updated if r["entityUrn"] == "urn:li:tag:a"] == [
        *values
    ]
    assert _record("b", "B") in updated


@pytest.fixture(params=GOLDEN_FILES, ids=lambda path: path.stem)
def committed_copy(request, tmp_path) -> Path:
    copied = tmp_path / "golden.json"
    copied.write_bytes(request.param.read_bytes())
    return copied


def test_update_leaves_a_matching_golden_file_unchanged(committed_copy, tmp_path):
    before = committed_copy.read_bytes()
    output = _read(committed_copy)
    for record in output:
        record["systemMetadata"]["lastObserved"] += 1

    check_golden_file(_write(tmp_path / "output.json", output), committed_copy, update=True)

    assert committed_copy.read_bytes() == before


def test_update_changes_only_the_lines_of_the_record_that_differs(committed_copy, tmp_path):
    before = committed_copy.read_text("utf-8")
    output = _read(committed_copy)
    for record in output:
        record["systemMetadata"]["lastObserved"] += 1
    output[0]["aspect"]["json"]["displayName"] = "Renamed"
    output_path = _write(tmp_path / "output.json", output)

    check_golden_file(output_path, committed_copy, update=True)

    diff = list(difflib.ndiff(before.splitlines(), committed_copy.read_text("utf-8").splitlines()))
    added = [line[2:].strip() for line in diff if line.startswith("+ ")]
    seen = output[0]["systemMetadata"]["lastObserved"]
    assert added == ['"displayName": "Renamed",', f'"lastObserved": {seen},']
    check_golden_file(output_path, committed_copy, update=False)
