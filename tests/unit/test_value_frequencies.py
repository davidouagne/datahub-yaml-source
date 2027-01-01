"""The value of a frequency follows the rule of the property maps (#362, REQ-409).

Seam: `YamlSource`, for what a run emits and reports."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.metadata.schema_classes import DatasetProfileClass

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

PROFILE = (
    "aspectName: DATASET_PROFILE\ndataset: {platform: p, name: n}\ntimestampMillis: 1\n"
    "fieldProfiles:\n  - fieldPath: id\n  - fieldPath: code\n    distinctValueFrequencies:\n"
    "      - {value: a, frequency: 1}\n"
)
PATH = "fieldProfiles[1].distinctValueFrequencies[1].value"


def _source(tmp_path: Path, text: str, *, strict: bool = False) -> YamlSource:
    (tmp_path / "a.yml").write_text(text)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _run(tmp_path: Path, text: str) -> tuple[list[str], list[str]]:
    """The values of the frequencies that a normal run emits, and its problems."""
    source = _source(tmp_path, text)
    aspects = [wu.get_aspect_of_type(DatasetProfileClass) for wu in source.get_workunits()]
    values = [
        frequency.value
        for aspect in aspects
        if aspect
        for profile in aspect.fieldProfiles or []
        for frequency in profile.distinctValueFrequencies or []
    ]
    prefix = f"{tmp_path / 'a.yml'}: aspectName=DATASET_PROFILE "
    return values, [p.removeprefix(prefix) for p in source.report.document_problems]


@pytest.mark.parametrize(
    ("written", "emitted"),
    [
        ("no", "False"),
        ("1.10", "1.1"),
        ("", "None"),
        ("~", "None"),
        ("010", "8"),  # Not reported as a number in another base on top of it.
        ("12:30", "750"),
        ("2026-01-31T10:00:00Z", "2026-01-31 10:00:00+00:00"),
    ],
)
def test_a_rewritten_value_is_reported_once_and_emitted_as_before(
    tmp_path: Path, written: str, emitted: str
):
    values, problems = _run(tmp_path, f"{PROFILE}      - value: {written}\n        frequency: 2\n")

    assert values == ["a", emitted]
    shown = f"{PATH}: {written}".rstrip()
    assert problems == [f"line 9: '{shown}' is emitted as '{emitted}': quote it"]


@pytest.mark.parametrize(("written", "emitted"), [("[1, 010]", "[1, 8]"), ("{b: 010}", "{'b': 8}")])
def test_a_list_or_a_mapping_is_reported(tmp_path: Path, written: str, emitted: str):
    values, problems = _run(tmp_path, f"{PROFILE}      - value: {written}\n        frequency: 2\n")

    assert values == ["a", emitted]
    assert [p for p in problems if "unexpected" not in p] == [
        f"line 9: '{PATH}' is a list or a mapping, emitted as \"{emitted}\": write it as text"
    ]


@pytest.mark.parametrize("written", ["5", "1.5", "'1.10'", "'no'", "true", "False", "2026-01-31"])
def test_a_value_emitted_as_written_is_not_reported(tmp_path: Path, written: str):
    _, problems = _run(tmp_path, f"{PROFILE}      - {{value: {written}, frequency: 2}}\n")

    assert problems == []


def test_a_document_reports_its_values_together(tmp_path: Path):
    items = "      - {value: no, frequency: 2}\n      - {value: 1.10, frequency: 3}\n"

    _, [problem] = _run(tmp_path, f"{PROFILE}{items}")

    assert "line 9: " in problem
    assert "; line 10: 'fieldProfiles[1].distinctValueFrequencies[2].value: 1.10'" in problem


def test_a_value_brought_by_an_anchor_or_a_merge_is_reported(tmp_path: Path):
    items = "      - {<<: {value: no}, frequency: 2}\n"

    _, [problem] = _run(tmp_path, f"{PROFILE}{items}")

    assert f"'{PATH}: no'" in problem


def test_a_number_shared_with_another_field_is_reported_once(tmp_path: Path):
    text = f"{PROFILE}      - {{value: &v 010, frequency: 2}}\nrowCount: *v\n"

    _, [problem] = _run(tmp_path, text)

    assert f"'{PATH}: 010' is emitted as '8'" in problem


def test_a_number_too_long_to_show_does_not_stop_the_run(tmp_path: Path):
    text = f"{PROFILE}      - {{value: 0x{'F' * 6000}, frequency: 2}}\n---\nkind: TAG\nname: ok\n"
    source = _source(tmp_path, text)

    assert "urn:li:tag:ok" in {wu.get_urn() for wu in source.get_workunits()}
    assert len(source.report.document_problems) == 1  # Its document fails to build.


def test_a_strict_run_fails_before_anything_is_emitted(tmp_path: Path):
    text = f"kind: TAG\nname: t\n---\n{PROFILE}      - {{value: no, frequency: 2}}\n"
    emitted = []

    with pytest.raises(ConfigurationError, match="value: no' is emitted as 'False'"):
        for wu in _source(tmp_path, text, strict=True).get_workunits():
            emitted.append(wu)

    assert emitted == []
