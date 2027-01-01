"""The version of a structured property definition (#363, REQ-414).

Seams: `YamlSource`, for what a run emits and reports, and the generated JSON Schema, for what
an editor accepts."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from jsonschema import Draft202012Validator

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))

from generate_json_schema import build_schema

DEFINITION = "kind: STRUCTURED_PROPERTY\nqualifiedName: p\nvalueType: string\n"

ACCEPTED = ['"20261231000000"', "20261231000000", '"00000000000000"', "99999999999999"]
REFUSED = [
    "v1",
    "20261231",
    '"20261231"',
    "202612310000001",
    '"202612310000001"',
    "-2026123100000",
    "true",
    "20261231000000.5",
    "20261231000000.0",
    '"2026.1231.0000"',
    '" 20261231000000"',
    '"20261231000000\\n"',
    f'"{chr(0xFF12)}0261231000000"',  # A digit, but a full-width one.
    "[20261231000000]",
    "2026-12-31",
    "",
    "~",
    '""',
]


def _source(tmp_path: Path, text: str, *, strict: bool = False) -> YamlSource:
    (tmp_path / "a.yml").write_text(text, encoding="utf-8")
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _run(tmp_path: Path, text: str) -> tuple[dict[str, Any] | None, list[str]]:
    """The definition that a normal run emits, and its problems."""
    source = _source(tmp_path, text)
    [definition] = [
        json.loads(wu.metadata.to_obj()["aspect"]["value"])
        for wu in source.get_workunits()
        if wu.metadata.aspectName == "propertyDefinition"
    ] or [None]
    return definition, source.report.document_problems


@pytest.mark.parametrize("written", ACCEPTED)
def test_a_version_is_emitted_as_text_with_or_without_quotes(tmp_path: Path, written: str):
    definition, problems = _run(tmp_path, f"{DEFINITION}version: {written}\n")

    assert problems == []
    assert definition is not None
    assert definition["version"] == written.strip('"')


def test_without_a_version_none_is_emitted(tmp_path: Path):
    definition, problems = _run(tmp_path, DEFINITION)

    assert problems == []
    assert definition is not None
    assert "version" not in definition


@pytest.mark.parametrize("written", REFUSED)
def test_anything_but_14_digits_skips_the_document(tmp_path: Path, written: str):
    definition, [problem] = _run(tmp_path, f"{DEFINITION}version: {written}\n")

    assert definition is None
    assert "version" in problem
    assert "must be exactly 14 digits, such as 20261231000000" in problem


def test_a_strict_run_fails_before_anything_is_emitted(tmp_path: Path):
    source = _source(tmp_path, f"kind: TAG\nname: t\n---\n{DEFINITION}version: v1\n", strict=True)
    emitted = []

    with pytest.raises(ConfigurationError, match="must be exactly 14 digits"):
        for wu in source.get_workunits():
            emitted.append(wu)

    assert emitted == []


@pytest.mark.parametrize("written", [*ACCEPTED, *REFUSED])
def test_the_json_schema_accepts_the_same_versions(written: str):
    document = yaml.safe_load(f"{DEFINITION}version: {written}\n")
    if written == "2026-12-31":  # JSON has no date: an editor sees a text.
        document["version"] = written

    accepted = Draft202012Validator(build_schema()).is_valid(document)

    # For JSON Schema, 20261231000000.0 is an integer; and Python's `$` lets a last newline by.
    if written not in ("20261231000000.0", '"20261231000000\\n"'):
        assert accepted == (written in ACCEPTED)
