"""Compare an ingestion output with a golden file, without the SDK's helper.

The SDK's `check_golden_file` doesn't work on native Windows: it writes by name to a
temporary file outside the working directory, which fails there in a way that depends on
the SDK version. The golden tests use this module on Windows only.
"""

import json
import os
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import pytest
from datahub.ingestion.sink.file import write_metadata_file

Record = dict[str, Any]


def check_golden_file(output_path: Path, golden_path: Path, *, update: bool) -> None:
    """Fail the test if the output differs from the golden file, or update that file instead.

    An update keeps the records that didn't change as they are, `systemMetadata` included,
    and a golden file that already matches isn't written.
    """
    output = json.loads(output_path.read_text(encoding="utf-8"))
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    expected, actual = _normalize(golden), _normalize(output)
    if actual == expected:
        return
    if update:
        # A relative path: older SDK versions read a drive letter as a URL scheme.
        write_metadata_file(Path(os.path.relpath(golden_path)), _merge(golden, output))
        return
    differing = {_key(r) for r in actual if r not in expected}
    differing |= {_key(r) for r in expected if r not in actual}
    details = "\n".join(f"  {urn} {aspect}" for urn, aspect in sorted(differing))
    pytest.fail(
        f"{golden_path.name} differs from the output "
        f"(use `pytest --update-golden-files` to update):\n"
        f"{details or '  same records, repeated or ordered differently'}",
        pytrace=False,
    )


def _key(record: Record) -> tuple[str, str]:
    return record.get("entityUrn", ""), record.get("aspectName", "")


def _content(record: Record) -> Record:
    """The record without its run-specific `systemMetadata`."""
    return {k: v for k, v in record.items() if k != "systemMetadata"}


def _normalize(records: list[Record]) -> list[Record]:
    """Ignore the order of records, except between those of the same entity and aspect."""
    return sorted((_content(r) for r in records), key=_key)


def _merge(golden: list[Record], output: list[Record]) -> list[Record]:
    """The output's records, at the place and with the `systemMetadata` they have in `golden`."""
    positions: dict[tuple[str, str], list[int]] = defaultdict(list)
    for position, record in enumerate(golden):
        positions[_key(record)].append(position)
    outputs: dict[tuple[str, str], list[Record]] = defaultdict(list)
    for record in output:
        outputs[_key(record)].append(record)

    # What replaces each golden record: itself, its new version, nothing, or several records.
    slots: list[list[Record]] = [[] for _ in golden]
    for key, places in positions.items():
        new = outputs.pop(key, [])
        matcher = SequenceMatcher(
            None, [_fingerprint(golden[p]) for p in places], [_fingerprint(r) for r in new], False
        )
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                for place in places[i1:i2]:
                    slots[place].append(golden[place])
                continue
            changed = new[j1:j2]
            for place in places[i1:i2]:
                slots[place].extend(changed[:1])
                changed = changed[1:]
            slots[places[max(i2 - 1, 0)]].extend(changed)
    merged = [record for slot in slots for record in slot]

    # Aspects the golden file didn't have: after their entity's other records, or at the end.
    for (urn, _), records in outputs.items():
        same_entity = [i for i, record in enumerate(merged) if record.get("entityUrn") == urn]
        end = same_entity[-1] + 1 if same_entity else len(merged)
        merged[end:end] = records
    return merged


def _fingerprint(record: Record) -> str:
    return json.dumps(_content(record), sort_keys=True)
