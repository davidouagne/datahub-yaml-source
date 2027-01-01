"""The schedule of a FRESHNESS assertion: what each `scheduleType` emits and requires (#342)."""

from pathlib import Path
from typing import Any

import pytest
from datahub.ingestion.api.common import PipelineContext
from datahub.metadata.schema_classes import AssertionInfoClass

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

ENTITY = "urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)"


def _run(tmp_path: Path, schedule: str) -> tuple[list[dict[str, Any]], list[str]]:
    """The schedules that a run emits for one assertion, and its Document problems."""
    (tmp_path / "a.yml").write_text(
        "kind: ASSERTION\nid: a\n"
        f'assertion: {{type: FRESHNESS, entityUrn: "{ENTITY}", {schedule}}}\n'
    )
    source = YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=False
        ),
        PipelineContext(run_id="t"),
    )
    aspects = [wu.get_aspect_of_type(AssertionInfoClass) for wu in source.get_workunits()]
    schedules = [
        aspect.freshnessAssertion.schedule.to_obj()
        for aspect in aspects
        if aspect and aspect.freshnessAssertion
    ]
    return schedules, source.report.document_problems


@pytest.mark.parametrize(
    ("interval", "emitted"),
    [
        ("{unit: HOUR, multiple: 6}", {"unit": "HOUR", "multiple": 6}),
        ("{unit: DAY}", {"unit": "DAY", "multiple": 1}),
    ],
)
def test_a_fixed_interval_is_emitted_without_a_cron(
    tmp_path: Path, interval: str, emitted: dict[str, Any]
):
    schedules, problems = _run(tmp_path, f"scheduleType: FIXED_INTERVAL, fixedInterval: {interval}")

    assert schedules == [{"type": "FIXED_INTERVAL", "fixedInterval": emitted}]
    assert problems == []


def test_since_the_last_check_is_emitted_alone(tmp_path: Path):
    schedules, problems = _run(tmp_path, "scheduleType: SINCE_THE_LAST_CHECK")

    assert schedules == [{"type": "SINCE_THE_LAST_CHECK"}]
    assert problems == []


@pytest.mark.parametrize(
    ("schedule", "missing"),
    [
        ("scheduleType: CRON", "cron"),
        ("freshnessType: DATASET_CHANGE", "cron"),  # CRON is the default.
        ('scheduleType: CRON, cron: ""', "cron"),
        ('scheduleType: CRON, cron: "  "', "cron"),
        ("scheduleType: FIXED_INTERVAL", "fixedInterval"),
        ('scheduleType: FIXED_INTERVAL, cron: "0 8 * * *"', "fixedInterval"),
        ("fixedInterval: {unit: DAY}", "cron"),
    ],
)
def test_an_incomplete_schedule_fails_its_document(tmp_path: Path, schedule: str, missing: str):
    schedules, problems = _run(tmp_path, schedule)

    assert schedules == []
    problem = problems[-1]  # After the field of another schedule type, if any.
    assert "ASSERTION 'a'" in problem
    assert f"missing '{missing}'" in problem


@pytest.mark.parametrize("schedule_type", ["", "scheduleType: CRON, "])
def test_a_cron_is_emitted_in_utc_unless_a_timezone_is_given(tmp_path: Path, schedule_type: str):
    schedules, _ = _run(tmp_path, f'{schedule_type}cron: "0 8 * * *"')
    assert schedules == [{"type": "CRON", "cron": {"cron": "0 8 * * *", "timezone": "UTC"}}]

    schedules, _ = _run(tmp_path, f'{schedule_type}cron: "0 8 * * *", timezone: Europe/Paris')
    assert schedules == [
        {"type": "CRON", "cron": {"cron": "0 8 * * *", "timezone": "Europe/Paris"}}
    ]


ALL_FIELDS = 'cron: "0 8 * * *", timezone: UTC, fixedInterval: {unit: DAY}'


@pytest.mark.parametrize(
    ("schedule_type", "emitted", "unused"),
    [
        ("CRON", {"cron": {"cron": "0 8 * * *", "timezone": "UTC"}}, ["fixedInterval"]),
        (
            "FIXED_INTERVAL",
            {"fixedInterval": {"unit": "DAY", "multiple": 1}},
            ["cron", "timezone"],
        ),
        ("SINCE_THE_LAST_CHECK", {}, ["cron", "fixedInterval", "timezone"]),
    ],
)
def test_the_fields_of_another_schedule_type_are_reported_and_not_emitted(
    tmp_path: Path, schedule_type: str, emitted: dict[str, Any], unused: list[str]
):
    schedules, problems = _run(tmp_path, f"scheduleType: {schedule_type}, {ALL_FIELDS}")

    assert schedules == [{"type": schedule_type, **emitted}]
    [problem] = problems
    assert problem.endswith(f": {[f'assertion.{field}' for field in unused]}")


@pytest.mark.parametrize(
    ("interval", "field"),
    [
        ("{unit: DAY, multiple: 0}", "multiple"),
        ("{unit: DAY, multiple: 1.5}", "multiple"),
        ("{unit: FORTNIGHT}", "unit"),
        ("{multiple: 6}", "unit"),
    ],
)
def test_an_invalid_interval_is_refused(tmp_path: Path, interval: str, field: str):
    schedules, problems = _run(tmp_path, f"scheduleType: FIXED_INTERVAL, fixedInterval: {interval}")

    assert schedules == []
    [problem] = problems
    assert f"assertion.fixedInterval.{field}" in problem
