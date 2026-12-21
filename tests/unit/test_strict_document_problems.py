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
def test_a_strict_run_that_writes_nothing_fails_the_same_way(tmp_path: Path, mode: str):
    # Problems of the documents, not of the server: a dry run is where to catch them.
    source = _source(tmp_path, UNDECLARED_TAG, strict=True, **{mode: True})

    with pytest.raises(ConfigurationError, match="does_not_exist"):
        list(source.get_workunits())
