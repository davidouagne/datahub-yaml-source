"""fail_on_unresolved_reference fails a run on its Document problems, before any write (#216)."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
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


# DATASET is an assertion type the builder refuses (deprecated upstream for VOLUME).
UNBUILDABLE = """\
kind: ASSERTION
id: bad-assertion
assertion:
  type: DATASET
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
    assert str(raised.value) == f"Document problems under fail_on_unresolved_reference: {problem}"
    assert [list(w.context) for w in source.get_report().warnings] == [[problem]]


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
