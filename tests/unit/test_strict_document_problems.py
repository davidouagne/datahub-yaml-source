"""fail_on_unresolved_reference fails a run on its Document problems, before any write (#216)."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.api.decorators import SupportStatus

from datahub_yaml_source.yaml_source import (
    DOCUMENT_PROBLEMS_ERROR,
    UNUSABLE_ENTRY_ERROR,
    YamlSource,
)
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

UNDECLARED_TAG = """\
kind: DATASET
name: db.patient
platform: postgres
tags: [does_not_exist]
"""


def _source(
    tmp_path: Path, yaml: str, *, strict: bool, dry_run: bool = False, preview: bool = False
) -> YamlSource:
    (tmp_path / "documents.yml").write_text(yaml)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t", dry_run=dry_run, preview_mode=preview),
    )


def test_an_undeclared_reference_fails_a_strict_run_before_anything_is_emitted(tmp_path: Path):
    source = _source(tmp_path, UNDECLARED_TAG, strict=True)
    emitted = []

    with pytest.raises(ConfigurationError, match="does_not_exist"):
        for wu in source.get_workunits():
            emitted.append(wu)

    assert emitted == []


def test_without_the_option_an_undeclared_reference_warns_and_is_emitted(tmp_path: Path):
    source = _source(tmp_path, UNDECLARED_TAG, strict=False)

    aspects = [wu.metadata.aspectName for wu in source.get_workunits()]

    assert "globalTags" in aspects
    assert "Reference to an undeclared entity" in [w.title for w in source.get_report().warnings]


# A column link with no dataset-level logicalParent: skipped (#202).
SKIPPED_COLUMN_LINK = """\
kind: DATASET
name: db.encounter
platform: postgres
schema:
  fields:
    - fieldPath: encounter_id
      type: string
      logicalParent: id
"""


def test_every_document_problem_is_listed_in_one_error(tmp_path: Path):
    source = _source(tmp_path, UNDECLARED_TAG + "---\n" + SKIPPED_COLUMN_LINK, strict=True)

    with pytest.raises(ConfigurationError) as raised:
        list(source.get_workunits())

    assert "does_not_exist" in str(raised.value)
    assert "db.encounter" in str(raised.value)


# The builder refuses a VOLUME assertion without a value to compare with.
UNBUILDABLE = """\
kind: ASSERTION
id: bad-assertion
assertion:
  type: VOLUME
  entityUrn: 'urn:li:dataset:(urn:li:dataPlatform:x,y,PROD)'
"""


def test_a_document_that_fails_to_build_fails_a_strict_run(tmp_path: Path):
    source = _source(tmp_path, UNBUILDABLE, strict=True)

    with pytest.raises(ConfigurationError, match="bad-assertion"):
        list(source.get_workunits())


def test_the_error_lists_every_problem_however_many(tmp_path: Path):
    # The report keeps only a sample of its lists; the error must not.
    tags = ", ".join(f"missing_{i:02d}" for i in range(25))
    source = _source(tmp_path, UNDECLARED_TAG.replace("does_not_exist", tags), strict=True)

    with pytest.raises(ConfigurationError) as raised:
        list(source.get_workunits())

    assert all(f"missing_{i:02d}" in str(raised.value) for i in range(25))


@pytest.mark.parametrize("mode", ["dry_run", "preview"])
def test_a_strict_dry_run_or_preview_fails_the_same_way(tmp_path: Path, mode: str):
    # Problems of the documents, not of the server: a dry run is where to catch them.
    source = _source(tmp_path, UNDECLARED_TAG, strict=True, **{mode: True})

    with pytest.raises(ConfigurationError, match="does_not_exist"):
        list(source.get_workunits())


# One of each kind of problem found while loading (#252), and how it is described.
LOADING_PROBLEMS = {
    "kind: TAG\nname: a\nnot_a_field: x\n": "kind=TAG unexpected field(s): ['not_a_field']",
    "kind: NOT_A_KIND\n": "Invalid document: ",
    "kind: TAG\nname: b\nname: c\n": "key 'name' already set on line 2",
}


def test_the_report_holds_the_problems_found_while_loading_then_building(tmp_path: Path):
    for i, document in enumerate(LOADING_PROBLEMS):
        (tmp_path / f"{i}.yml").write_text(document)
    source = _source(tmp_path, UNDECLARED_TAG, strict=False)  # documents.yml, read last

    list(source.get_workunits())

    problems = source.report.document_problems
    expected = [*LOADING_PROBLEMS.values(), "undeclared tag 'does_not_exist'"]
    assert len(problems) == len(expected)
    assert all(part in problem for part, problem in zip(expected, problems, strict=True))


@pytest.mark.parametrize("document", LOADING_PROBLEMS, ids=["field", "document", "key"])
def test_a_strict_run_stops_at_the_first_loading_problem_and_reports_it(
    tmp_path: Path, document: str
):
    source = _source(tmp_path, document, strict=True)
    (tmp_path / "later.yml").write_text("kind: TAG\nname: x\nlater_problem: x\n")

    with pytest.raises(ConfigurationError) as raised:
        list(source.get_workunits())

    (problem,) = source.report.document_problems
    assert LOADING_PROBLEMS[document] in problem
    assert str(raised.value) == f"{DOCUMENT_PROBLEMS_ERROR}: {problem}"
    assert [list(w.context) for w in source.get_report().warnings] == [[problem]]


def test_a_strict_run_stops_at_the_first_unusable_path_entry(tmp_path: Path):
    first, second = str(tmp_path / "first"), str(tmp_path / "second")
    source = YamlSource(
        YamlSourceConfig(
            path=[first, second], check_credentials=False, fail_on_unresolved_reference=True
        ),
        PipelineContext(run_id="t"),
    )

    with pytest.raises(ConfigurationError) as raised:
        list(source.get_workunits())

    assert str(raised.value) == (f"{UNUSABLE_ENTRY_ERROR}: {first}: does not exist")
    assert [list(f.context) for f in source.get_report().failures] == [[f"{first}: does not exist"]]
    assert source.report.document_problems == []


# A `kind` that is a list or a mapping, and how the report shows it (#285).
UNHASHABLE_KINDS = {"[TAG]": "Unknown kind '['TAG']'", "{a: b}": "Unknown kind '{'a': 'b'}'"}


@pytest.mark.parametrize("kind", UNHASHABLE_KINDS)
def test_a_kind_that_is_a_list_or_a_mapping_fails_only_its_own_document(tmp_path: Path, kind: str):
    source = _source(tmp_path, f"kind: {kind}\nname: bad\n---\nkind: TAG\nname: ok\n", strict=False)

    assert {wu.get_urn() for wu in source.get_workunits()} == {"urn:li:tag:ok"}
    [problem] = source.get_report().document_problems
    assert "documents.yml" in problem
    assert UNHASHABLE_KINDS[kind] in problem


@pytest.mark.parametrize("kind", UNHASHABLE_KINDS)
def test_a_kind_that_is_a_list_or_a_mapping_fails_a_strict_run(tmp_path: Path, kind: str):
    source = _source(tmp_path, f"kind: TAG\nname: ok\n---\nkind: {kind}\nname: bad\n", strict=True)
    emitted = []

    with pytest.raises(ConfigurationError, match=r"documents\.yml") as raised:
        for wu in source.get_workunits():
            emitted.append(wu)

    assert emitted == []
    assert UNHASHABLE_KINDS[kind] in str(raised.value)


# YAML values that PyYAML can't build, and the cause as the report gives it (#287).
INVALID_VALUES = {
    "2024-13-45": "month must be in 1..12",
    "2024-01-01 25:00:00": "hour must be in 0..23",
    "2024-01-01T10:00:00+99:00": "offset must be",
    "!!int abc": "invalid literal for int()",
    "!!int ''": "IndexError",
    "!!float abc": "could not convert string to float",
    "!!bool abc": "KeyError",
    "!!timestamp abc": "AttributeError",
    "0b_": "invalid literal for int()",
    "0x_": "invalid literal for int()",
    "1" * 5000: "4300 digits",
}
_SHOWN = 20  # The report shows the start of a very long value.


def _assert_strict_run_fails(source: YamlSource) -> None:
    emitted = []
    with pytest.raises(ConfigurationError, match=r"documents\.yml: Failed to parse YAML"):
        for wu in source.get_workunits():
            emitted.append(wu)
    assert emitted == []


def _with_a_valid_file(tmp_path: Path, bad: str, *, strict: bool) -> YamlSource:
    """`bad` as documents.yml, read before a valid file."""
    (tmp_path / "later.yml").write_text("kind: TAG\nname: later\n")
    return _source(tmp_path, bad, strict=strict)


@pytest.mark.parametrize("value", INVALID_VALUES, ids=lambda value: value[:_SHOWN])
def test_a_value_that_cannot_be_built_fails_only_its_own_file(tmp_path: Path, value: str):
    source = _with_a_valid_file(
        tmp_path, f"kind: TAG\nname: ok\n---\nkind: TAG\ndescription: {value}\n", strict=False
    )

    assert {wu.get_urn() for wu in source.get_workunits()} == {"urn:li:tag:later"}
    [problem] = source.report.document_problems
    assert "documents.yml: Failed to parse YAML" in problem
    assert "line 5" in problem
    assert value[:_SHOWN] in problem
    assert INVALID_VALUES[value] in problem


@pytest.mark.parametrize("value", INVALID_VALUES, ids=lambda value: value[:_SHOWN])
def test_a_value_that_cannot_be_built_fails_a_strict_run(tmp_path: Path, value: str):
    _assert_strict_run_fails(
        _with_a_valid_file(tmp_path, f"kind: TAG\nname: {value}\n", strict=True)
    )


def test_a_key_that_cannot_be_built_is_reported_with_its_line(tmp_path: Path):
    bad = "kind: TAG\nname: x\n2024-13-45: y\n"
    source = _with_a_valid_file(tmp_path, bad, strict=False)

    assert {wu.get_urn() for wu in source.get_workunits()} == {"urn:li:tag:later"}
    [problem] = source.report.document_problems
    assert "month must be in 1..12" in problem
    assert "line 3" in problem
    _assert_strict_run_fails(_with_a_valid_file(tmp_path, bad, strict=True))


@pytest.mark.parametrize(
    ("value", "shown"),
    [(f"&{'a' * 100} 2024-13-45", "2024-13-45"), (f"!!float {'x' * 100_000}", "x" * _SHOWN)],
    ids=["after a long anchor", "very long"],
)
def test_the_message_shows_the_value_and_stays_short(tmp_path: Path, value: str, shown: str):
    source = _with_a_valid_file(tmp_path, f"kind: TAG\nname: {value}\n", strict=False)

    list(source.get_workunits())

    [problem] = source.report.document_problems
    assert shown in problem
    assert "line 2" in problem
    assert len(problem.removeprefix(str(tmp_path))) < 500


def test_a_file_nested_too_deep_fails_only_itself(tmp_path: Path):
    bad = "kind: TAG\nname: x\ndescription: " + "[" * 3000 + "]" * 3000
    source = _with_a_valid_file(tmp_path, bad, strict=False)

    assert {wu.get_urn() for wu in source.get_workunits()} == {"urn:li:tag:later"}
    [problem] = source.report.document_problems
    assert "documents.yml: Failed to parse YAML" in problem
    _assert_strict_run_fails(_with_a_valid_file(tmp_path, bad, strict=True))


@pytest.mark.parametrize(
    "problem",
    ["kind: TAG\nname: x\nunknown: 1\n", "kind: DATA_PRODUCT\nid: p\nname: P\ntags: [gone]\n"],
    ids=["while loading", "while compiling"],
)
def test_a_recipe_without_the_option_is_strict(tmp_path: Path, problem: str):
    (tmp_path / "a.yml").write_text(f"kind: TAG\nname: ok\n---\n{problem}")
    recipe = {"path": str(tmp_path), "check_credentials": False}
    emitted = []

    with pytest.raises(ConfigurationError, match="fail_on_unresolved_reference: false"):
        for wu in YamlSource.create(recipe, PipelineContext(run_id="t")).get_workunits():
            emitted.append(wu)
    assert emitted == []

    # Turned off, the run warns and goes on.
    source = YamlSource.create(
        {**recipe, "fail_on_unresolved_reference": False}, PipelineContext(run_id="t")
    )
    assert "urn:li:tag:ok" in {wu.get_urn() for wu in source.get_workunits()}
    assert len(source.report.document_problems) == len(source.report.warnings) == 1
    assert not source.report.failures


def test_the_source_and_the_package_are_beta():
    pyproject = (Path(__file__).parents[2] / "pyproject.toml").read_text(encoding="utf-8")

    assert YamlSource.get_support_status() == SupportStatus.BETA
    assert '"Development Status :: 4 - Beta"' in pyproject
