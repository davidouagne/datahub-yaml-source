from pathlib import Path

import pytest

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.path_entries import LocalPathEntry


def test_a_local_entry_lists_yml_and_yaml_recursively(tmp_path: Path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "one.yml").write_text("kind: TAG\nname: a\n")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "two.yaml").write_text("kind: TAG\nname: b\n")
    (tmp_path / "ignore.txt").write_text("not yaml")

    found = LocalPathEntry(str(tmp_path)).list_files().files

    assert {Path(p).name for p in found} == {"one.yml", "two.yaml"}


def test_load_repository_parses_multi_document_file(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: TAG\nname: pii\n---\nkind: DOMAIN\nid: d1\nname: Domain One\n"
    )

    errors = []
    repo = load_repository(
        [LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: errors.append((path, msg))
    )

    assert not errors
    assert len(repo.tags) == 1
    assert repo.tags[0].name == "pii"
    assert len(repo.domains) == 1
    assert repo.domains[0].id == "d1"


def test_load_repository_skips_invalid_document_but_keeps_valid_ones(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: TAG\nname: pii\n---\nkind: DATASET\nname: missing_platform\n"
    )

    errors = []
    repo = load_repository(
        [LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: errors.append((path, msg))
    )

    assert len(errors) == 1
    assert "Invalid document" in errors[0][1]
    assert len(repo.tags) == 1
    assert len(repo.datasets) == 0


def test_load_repository_skips_unknown_kind_and_continues(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: NOT_A_KIND\nname: mystery\n---\nkind: TAG\nname: ok\n"
    )

    errors = []
    repo = load_repository(
        [LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: errors.append((path, msg))
    )

    assert len(errors) == 1
    assert len(repo.tags) == 1


def test_load_repository_handles_malformed_yaml_file(tmp_path: Path):
    (tmp_path / "broken.yml").write_text("kind: TAG\nname: [unterminated\n")

    errors = []
    repo = load_repository(
        [LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: errors.append((path, msg))
    )

    assert len(errors) == 1
    assert "Failed to parse YAML" in errors[0][1]
    assert len(repo.tags) == 0


def test_load_repository_skips_empty_documents_between_separators(tmp_path: Path):
    (tmp_path / "assets.yml").write_text("---\nkind: TAG\nname: a\n---\n---\nkind: TAG\nname: b\n")

    errors = []
    repo = load_repository(
        [LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: errors.append((path, msg))
    )

    assert not errors
    assert len(repo.tags) == 2


def test_load_repository_invokes_on_file_scanned_once_per_file(tmp_path: Path):
    (tmp_path / "a.yml").write_text("kind: TAG\nname: a\n")
    (tmp_path / "b.yaml").write_text("kind: TAG\nname: b\n")

    scanned = []
    load_repository(
        [LocalPathEntry(str(tmp_path))],
        on_error=lambda path, msg: None,
        on_file_scanned=lambda path: scanned.append(path),
    )

    assert len(scanned) == 2


def test_load_repository_reports_unknown_field_but_still_parses_document(tmp_path: Path):
    # `glossaryTerms` is not a valid field on TAG per the entity registry
    # (see models.py's Has* mixin matrix) -- neither is the misspelled `nam`.
    (tmp_path / "assets.yml").write_text(
        "kind: TAG\nname: pii\nglossaryTerms: [oops]\n---\nkind: TAG\nnam: typo\nname: ok\n"
    )

    unknown = []
    repo = load_repository(
        [LocalPathEntry(str(tmp_path))],
        on_error=lambda path, msg: None,
        on_unknown_fields=lambda path, kind, fields: unknown.append((kind, fields)),
    )

    assert len(repo.tags) == 2
    assert unknown == [("TAG", ["glossaryTerms"]), ("TAG", ["nam"])]


def test_load_repository_does_not_flag_raw_aspect_extra_fields_as_unknown(tmp_path: Path):
    # RawAspectDoc's extra fields ARE its payload -- must never be reported.
    (tmp_path / "assets.yml").write_text(
        "aspectName: DATASET_PROFILE\n"
        "dataset: {platform: postgres, name: x, env: PROD}\n"
        "rowCount: 100\n"
    )

    unknown = []
    load_repository(
        [LocalPathEntry(str(tmp_path))],
        on_error=lambda path, msg: None,
        on_unknown_fields=lambda path, kind, fields: unknown.append((kind, fields)),
    )

    assert unknown == []


def test_load_repository_parses_query(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: QUERY\nid: q_patients_actifs\nstatement: select 1\n"
    )

    repo = load_repository([LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: None)

    assert len(repo.queries) == 1
    assert repo.queries[0].id == "q_patients_actifs"
    assert repo.queries[0].statement == "select 1"


def test_load_repository_parses_incident(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: INCIDENT\nid: inc1\ntype: OPERATIONAL\n"
        "entities: ['urn:li:dataset:(urn:li:dataPlatform:postgres,x,PROD)']\n"
    )

    repo = load_repository([LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: None)

    assert len(repo.incidents) == 1
    assert repo.incidents[0].id == "inc1"
    assert repo.incidents[0].type == "OPERATIONAL"


def test_load_repository_parses_document(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: DOCUMENT\nid: runbook_patient\ntitle: Runbook patient\ntext: '## Steps'\n"
    )

    repo = load_repository([LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: None)

    assert len(repo.documents) == 1
    assert repo.documents[0].id == "runbook_patient"
    assert repo.documents[0].title == "Runbook patient"


def test_load_repository_parses_ml_entities(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: MLFEATURE_TABLE\nname: patient_features\nplatform: feast\n"
        "---\n"
        "kind: MLFEATURE\nfeatureNamespace: patient_features\nname: age_at_admission\n"
        "---\n"
        "kind: MLPRIMARY_KEY\nfeatureNamespace: patient_features\nname: patient_id\n"
        "sources: [{platform: postgres, name: ehr_public_patient, env: PROD, fieldPath: patient_id}]\n"
        "---\n"
        "kind: MLMODEL_GROUP\nname: readmission_risk\nplatform: mlflow\n"
        "---\n"
        "kind: MLMODEL\nname: readmission_risk_v3\nplatform: mlflow\n"
    )

    repo = load_repository([LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: None)

    assert len(repo.ml_feature_tables) == 1
    assert repo.ml_feature_tables[0].name == "patient_features"
    assert len(repo.ml_features) == 1
    assert repo.ml_features[0].featureNamespace == "patient_features"
    assert len(repo.ml_primary_keys) == 1
    assert repo.ml_primary_keys[0].sources[0].fieldPath == "patient_id"
    assert len(repo.ml_model_groups) == 1
    assert len(repo.ml_models) == 1
    assert repo.ml_models[0].platform == "mlflow"


def test_load_repository_parses_semantic_model_and_metric(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: SEMANTIC_MODEL\nplatform: dbt\npath: models/marts\nid: patients_actifs\n"
        "---\n"
        "kind: METRIC\nplatform: dbt\npath: models/marts\nid: taux_readmission\n"
        "semanticModel: {platform: dbt, path: models/marts, id: patients_actifs}\n"
    )

    repo = load_repository([LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: None)

    assert len(repo.semantic_models) == 1
    assert repo.semantic_models[0].id == "patients_actifs"
    assert len(repo.metrics) == 1
    assert repo.metrics[0].semanticModel.id == "patients_actifs"


def test_load_repository_parses_software_catalog(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: REPOSITORY\nid: aphp-pathling\nname: aphp/pathling\n"
        "---\n"
        "kind: API\nid: fhir-patient-search-api\nname: Recherche patients\n"
        "sourceRepository: aphp-pathling\n"
        "---\n"
        "kind: AGENT_SKILL\nid: fhir-query-skill\nname: Interrogation FHIR\n"
        "---\n"
        "kind: AI_AGENT\nid: cohort-builder-agent\nname: Agent cohorte\n"
        "dependencies: {skills: [fhir-query-skill]}\n"
        "---\n"
        "kind: SERVICE\nid: pathling-fhir-server\ndisplayName: Serveur FHIR\n"
        "apis: [fhir-patient-search-api]\n"
    )

    repo = load_repository([LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: None)

    assert len(repo.repositories) == 1
    assert repo.repositories[0].id == "aphp-pathling"
    assert len(repo.apis) == 1
    assert repo.apis[0].sourceRepository == "aphp-pathling"
    assert len(repo.agent_skills) == 1
    assert len(repo.ai_agents) == 1
    assert repo.ai_agents[0].dependencies.skills == ["fhir-query-skill"]
    assert len(repo.services) == 1
    assert repo.services[0].apis == ["fhir-patient-search-api"]


def test_load_repository_aggregates_across_multiple_files(tmp_path: Path):
    (tmp_path / "layer1").mkdir()
    (tmp_path / "layer1" / "assets.yml").write_text("kind: TAG\nname: from_layer1\n")
    (tmp_path / "layer2").mkdir()
    (tmp_path / "layer2" / "assets.yml").write_text("kind: TAG\nname: from_layer2\n")

    repo = load_repository([LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: None)

    assert {t.name for t in repo.tags} == {"from_layer1", "from_layer2"}


def test_load_repository_parses_chart(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: CHART\nname: patients_par_mois\nplatform: superset\n"
    )

    repo = load_repository([LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: None)

    assert len(repo.charts) == 1
    assert repo.charts[0].name == "patients_par_mois"
    assert repo.charts[0].platform == "superset"


def test_load_repository_parses_dashboard(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: DASHBOARD\nname: cockpit_patients\nplatform: superset\n"
        "charts:\n  - {platform: superset, name: patients_par_mois}\n"
    )

    repo = load_repository([LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: None)

    assert len(repo.dashboards) == 1
    assert repo.dashboards[0].name == "cockpit_patients"
    assert repo.dashboards[0].charts[0].name == "patients_par_mois"


def _duplicate_keys(tmp_path: Path, text: str) -> list[tuple[str, int, int]]:
    """(key, line, first line) of every duplicate key reported for a file holding `text`."""
    (tmp_path / "assets.yml").write_text(text)
    found = []
    load_repository(
        [LocalPathEntry(str(tmp_path))],
        on_error=lambda path, msg: None,
        on_duplicate_key=lambda path, key, line, first_line: found.append((key, line, first_line)),
    )
    return found


def test_load_repository_reports_a_duplicate_key_with_both_lines(tmp_path: Path):
    text = "kind: TAG\nname: pii\ndescription: x\nname: other\n"

    assert _duplicate_keys(tmp_path, text) == [("name", 4, 2)]


def test_load_repository_reports_duplicate_keys_at_any_depth_and_in_any_document(tmp_path: Path):
    text = """\
kind: TAG
name: pii
---
kind: DATASET
name: db.patient
platform: postgres
schema:
  fields:
    - fieldPath: id
      type: string
      type: number
"""

    assert _duplicate_keys(tmp_path, text) == [("type", 11, 10)]


def test_load_repository_reports_a_duplicate_key_of_a_raw_aspect(tmp_path: Path):
    # A missing `---` between two run events: the first one is lost.
    text = """\
aspectName: ASSERTION_RUN_EVENT
assertionUrn: urn:li:assertion:a
aspectName: ASSERTION_RUN_EVENT
assertionUrn: urn:li:assertion:b
"""

    assert _duplicate_keys(tmp_path, text) == [("aspectName", 3, 1), ("assertionUrn", 4, 2)]


def test_load_repository_compares_keys_as_yaml_reads_them(tmp_path: Path):
    text = 'kind: TAG\nname: pii\n"name": other\nproperties: {1: a, "1": b, 0x1: c}\n'

    assert _duplicate_keys(tmp_path, text) == [("name", 3, 2), ("0x1", 4, 4)]


def test_load_repository_accepts_the_same_key_in_different_mappings(tmp_path: Path):
    text = "kind: TAG\nname: pii\nproperties: {name: x}\n---\nkind: TAG\nname: gdpr\n"

    assert _duplicate_keys(tmp_path, text) == []


def test_load_repository_accepts_overriding_a_merged_key(tmp_path: Path):
    # `*derived` is itself merged again, so its own merge is inlined along the way.
    text = """\
kind: DATASET
name: db.patient
platform: postgres
schema:
  fields:
    - &base {fieldPath: id, type: string}
    - &derived
      <<: *base
      fieldPath: code
    - <<: *derived
      fieldPath: label
"""

    assert _duplicate_keys(tmp_path, text) == []


def test_load_repository_reports_a_duplicate_key_of_an_anchored_mapping_once(tmp_path: Path):
    text = """\
kind: DATASET
name: db.patient
platform: postgres
schema:
  fields:
    - &base {fieldPath: id, type: string, type: number}
    - *base
"""

    assert _duplicate_keys(tmp_path, text) == [("type", 6, 6)]


def test_load_repository_keeps_the_last_value_and_the_other_documents(tmp_path: Path):
    (tmp_path / "assets.yml").write_text(
        "kind: TAG\nname: pii\nname: other\n---\nkind: TAG\nname: gdpr\n"
    )

    errors = []
    repo = load_repository(
        [LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: errors.append((path, msg))
    )

    assert not errors
    assert [t.name for t in repo.tags] == ["other", "gdpr"]


def test_load_repository_reports_an_unusable_key_as_a_parse_error_and_continues(tmp_path: Path):
    (tmp_path / "a.yml").write_text("!!seq a: 1\n")
    (tmp_path / "b.yml").write_text("kind: TAG\nname: pii\n")

    errors = []
    repo = load_repository(
        [LocalPathEntry(str(tmp_path))], on_error=lambda path, msg: errors.append(msg)
    )

    [error] = errors
    assert "Failed to parse YAML" in error
    assert [t.name for t in repo.tags] == ["pii"]


def test_load_repository_reports_a_repeated_equals_key(tmp_path: Path):
    text = "kind: TAG\nname: pii\nproperties:\n  =: a\n  '=': b\n"

    assert _duplicate_keys(tmp_path, text) == [("=", 5, 4)]


def _write_tags(root: Path, *paths: str) -> None:
    """A TAG document per path, named after it."""
    for path in paths:
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"kind: TAG\nname: {path}\n")


def _scan(*directories: Path) -> tuple[list[str], list[list[str]]]:
    """The tags read from `directories`, and each report of skipped hidden files."""
    skipped = []
    repo = load_repository(
        [LocalPathEntry(str(directory)) for directory in directories],
        on_error=lambda path, msg: None,
        on_hidden_files_skipped=skipped.append,
    )
    return [tag.name for tag in repo.tags], skipped


def test_load_repository_skips_hidden_files_and_directories(tmp_path: Path):
    _write_tags(
        tmp_path, "a.yml", "sub/b.yaml", ".gitlab-ci.yml", ".github/workflows/c.yml", "sub/.d/e.yml"
    )

    names, skipped = _scan(tmp_path)

    assert names == ["a.yml", "sub/b.yaml"]
    assert [[Path(p).relative_to(tmp_path).as_posix() for p in paths] for paths in skipped] == [
        [".github/workflows/c.yml", ".gitlab-ci.yml", "sub/.d/e.yml"]
    ]


def test_load_repository_reads_an_entry_that_is_hidden_or_below_a_hidden_directory(tmp_path: Path):
    _write_tags(tmp_path, ".meta/a.yml", ".cache/repo/b.yml")

    assert _scan(tmp_path / ".meta", tmp_path / ".cache" / "repo") == (
        [".meta/a.yml", ".cache/repo/b.yml"],
        [],
    )


@pytest.mark.parametrize("order", [1, -1], ids=["parent first", "hidden first"])
def test_load_repository_reads_a_hidden_directory_that_is_also_an_entry(tmp_path: Path, order: int):
    _write_tags(tmp_path, "a.yml", ".meta/b.yml")

    names, skipped = _scan(*[tmp_path, tmp_path / ".meta"][::order])

    assert sorted(names) == [".meta/b.yml", "a.yml"]
    assert skipped == []


def test_load_repository_recognises_a_hidden_file_whatever_the_way_its_entry_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_tags(tmp_path, "a.yml", ".meta/b.yml", ".github/c.yml")
    monkeypatch.chdir(tmp_path)

    # `.github/c.yml` is skipped twice, `.meta/b.yml` skipped then read.
    names, [skipped] = _scan(Path(), tmp_path, tmp_path / ".meta")

    assert ".meta/b.yml" in names
    assert [Path(p).name for p in skipped] == ["c.yml"]
