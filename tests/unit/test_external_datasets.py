"""References to datasets declared nowhere in the tree, and `external_datasets` (#241)."""

import json
from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from pydantic import ValidationError

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

UNDECLARED_ENTITY = "Reference to an undeclared entity"
SUMMARY = "References to undeclared datasets"

GONE = "{platform: postgres, name: db.gone}"
GONE_COLUMN = "{platform: postgres, name: db.gone, fieldPath: id}"
GONE_URN = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.gone,PROD)"
GONE_DATASET = "kind: DATASET\nname: db.gone\nplatform: postgres\n"

VISIT = "kind: DATASET\nname: db.visit\nplatform: postgres\n"
VISIT_COLUMN = "{platform: postgres, name: db.visit, fieldPath: id}"

LINEAGE = f"{VISIT}upstreamLineage:\n  upstreams: [{{dataset: {GONE}}}]\n"
FOREIGN_KEY = f"""{VISIT}\
schema:
  fields: [{{fieldPath: id, type: string}}]
  foreignKeys:
    - {{name: fk, sourceFields: [{VISIT_COLUMN}], foreignDataset: {GONE}, foreignFields: [{GONE_COLUMN}]}}
"""
LOGICAL_PARENT = f"{VISIT}logicalParent: {GONE}\n"


def _source(
    tmp_path: Path, *documents: str, external: list[str] | None = None, strict: bool = False
) -> YamlSource:
    """A source over a tree holding each document in its own file."""
    for i, document in enumerate(documents):
        (tmp_path / f"{i}.yml").write_text(document)
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path),
            check_credentials=False,
            external_datasets=external,
            fail_on_unresolved_reference=strict,
        ),
        PipelineContext(run_id="t"),
    )


def _emit(source: YamlSource) -> str:
    """Everything the source emits, as JSON."""
    return json.dumps([wu.metadata.to_obj() for wu in source.get_workunits_internal()])


def _entries(source: YamlSource, level: str) -> list[tuple[str, str]]:
    """The (title, context) of each `warnings` or `infos` entry of the report."""
    return [
        (entry.title, context)
        for entry in getattr(source.get_report(), level)
        for context in entry.context
    ]


def test_an_undeclared_dataset_warns_when_the_tree_is_self_contained(tmp_path: Path):
    source = _source(tmp_path, LINEAGE, external=[])

    emitted = _emit(source)

    assert _entries(source, "warnings") == [
        (
            UNDECLARED_ENTITY,
            f"DATASET 'db.visit' references an undeclared dataset {GONE_URN}",
        )
    ]
    assert GONE_URN in emitted


JOB = """\
kind: DATA_JOB
jobId: load
name: Load
dataFlow: {orchestrator: airflow, flowId: daily, cluster: PROD}
"""
INSTANCE = """\
kind: DATA_PROCESS_INSTANCE
id: run1
name: Run
created: {timestampMillis: 1700000000000}
parentTemplate: {orchestrator: airflow, flowId: daily, cluster: PROD, jobId: load}
"""
ML_FEATURE = "kind: MLFEATURE\nfeatureNamespace: ns\nname: f\ndataType: ORDINAL\n"
SEMANTIC_MODEL = "kind: SEMANTIC_MODEL\nplatform: dbt\npath: sales\nid: orders\n"
METRIC = "kind: METRIC\nplatform: dbt\npath: sales\nid: revenue\nsemanticModel: {platform: dbt, path: sales, id: orders}\n"

# One document per place where a dataset can be named, and how the report names it.
REFERENCES = {
    "dataset lineage": (LINEAGE, "DATASET 'db.visit'"),
    "dataset column lineage": (
        f"{VISIT}upstreamLineage:\n  fineGrainedLineages:\n"
        f"    - {{upstream: {GONE_COLUMN}, downstream: {VISIT_COLUMN}}}\n",
        "DATASET 'db.visit'",
    ),
    "job input": (f"{JOB}inputDatasets: [{GONE}]\n", "DATA_JOB 'load'"),
    "job output": (f"{JOB}outputDatasets: [{GONE}]\n", "DATA_JOB 'load'"),
    "job column lineage": (
        f"{JOB}fineGrainedLineages:\n  - {{upstream: {GONE_COLUMN}, downstream: {GONE_COLUMN}}}\n",
        "DATA_JOB 'load'",
    ),
    "process instance input": (
        f"{INSTANCE}inputs: [{GONE}]\n",
        "DATA_PROCESS_INSTANCE 'run1'",
    ),
    "process instance output": (
        f"{INSTANCE}outputs: [{GONE}]\n",
        "DATA_PROCESS_INSTANCE 'run1'",
    ),
    "chart": (
        f"kind: CHART\nplatform: looker\nname: c\ninputDatasets: [{GONE}]\n",
        "CHART 'c'",
    ),
    "dashboard": (
        f"kind: DASHBOARD\nplatform: looker\nname: d\ninputDatasets: [{GONE}]\n",
        "DASHBOARD 'd'",
    ),
    "data product": (
        f'kind: DATA_PRODUCT\nid: p\nname: P\nassets: ["{GONE_URN}", "urn:li:chart:(looker,x)"]\n',
        "DATA_PRODUCT 'p'",
    ),
    "query": (
        f"kind: QUERY\nid: q\nstatement: SELECT 1\nsubjects: [{GONE}, {GONE_COLUMN}]\n",
        "QUERY 'q'",
    ),
    "assertion": (
        f'kind: ASSERTION\nid: a\nassertion: {{type: VOLUME, value: 1, entityUrn: "{GONE_URN}"}}\n',
        "ASSERTION 'a'",
    ),
    "incident": (
        f'kind: INCIDENT\nid: i\ntype: OPERATIONAL\ntitle: T\nentities: ["{GONE_URN}"]\n',
        "INCIDENT 'i'",
    ),
    "document": (
        f'kind: DOCUMENT\nid: doc\ntitle: T\ntext: t\nrelatedAssets: ["{GONE_URN}"]\n',
        "DOCUMENT 'doc'",
    ),
    "application": (
        f"kind: APPLICATION\nid: app\nname: App\napplicationLineage: {{consumes: [{{dataset: {GONE}}}]}}\n",
        "APPLICATION 'app'",
    ),
    "ml feature": (f"{ML_FEATURE}sources: [{GONE}]\n", "MLFEATURE 'ns.f'"),
    "ml primary key": (
        "kind: MLPRIMARY_KEY\nfeatureNamespace: ns\nname: k\ndataType: ORDINAL\n"
        f"sources: [{GONE}]\n",
        "MLPRIMARY_KEY 'ns.k'",
    ),
    "ml model": (
        f"kind: MLMODEL\nplatform: mlflow\nname: m\ntrainingData: [{{dataset: {GONE}}}]\n",
        "MLMODEL 'm'",
    ),
    "semantic model": (
        f"{SEMANTIC_MODEL}datasets: [{{alias: o, sourceDatasets: [{GONE}]}}]\n",
        "SEMANTIC_MODEL 'orders'",
    ),
    "metric": (f"{METRIC}datasetUpstreams: [{GONE}]\n", "METRIC 'revenue'"),
    "profile": (
        f"aspectName: DATASET_PROFILE\ndataset: {GONE}\ntimestampMillis: 1700000000000\n",
        "RAW_ASPECT 'DATASET_PROFILE'",
    ),
    "operation": (
        f"{VISIT}---\naspectName: OPERATION\ndataset: {{platform: postgres, name: db.visit}}\n"
        "timestampMillis: 1700000000000\nlastUpdatedTimestamp: 1700000000000\n"
        f"operationType: INSERT\naffectedDatasets: [{GONE}]\n",
        "RAW_ASPECT 'OPERATION'",
    ),
    "assertion run": (
        "aspectName: ASSERTION_RUN_EVENT\nassertionUrn: urn:li:assertion:a\n"
        f'timestampMillis: 1700000000000\nrunId: r\nasserteeUrn: "{GONE_URN}"\n',
        "RAW_ASPECT 'ASSERTION_RUN_EVENT'",
    ),
    "structured property": (
        "kind: STRUCTURED_PROPERTY\nqualifiedName: source\nvalueType: urn\nentityTypes: [dataset]\n"
        f'---\n{VISIT}structuredProperties: {{source: "{GONE_URN}"}}\n',
        "DATASET 'db.visit'",
    ),
}


@pytest.mark.parametrize(("document", "name"), REFERENCES.values(), ids=REFERENCES.keys())
def test_every_reference_to_an_undeclared_dataset_is_covered(
    tmp_path: Path, document: str, name: str
):
    self_contained = _source(tmp_path, document, external=[])
    unset = _source(tmp_path, document)
    expected = _source(tmp_path, document, external=[r"postgres:db\.gone"])

    emitted = [_emit(source) for source in (self_contained, unset, expected)]

    assert _entries(self_contained, "warnings") == [
        (UNDECLARED_ENTITY, f"{name} references an undeclared dataset {GONE_URN}")
    ]
    assert _entries(self_contained, "infos") == []
    assert _entries(unset, "warnings") == []
    assert [title for title, _ in _entries(unset, "infos")] == [SUMMARY]
    assert _entries(expected, "warnings") == _entries(expected, "infos") == []
    assert emitted[0] == emitted[1] == emitted[2]
    assert "db.gone" in emitted[0]


@pytest.mark.parametrize("document", [FOREIGN_KEY, LOGICAL_PARENT], ids=["foreign key", "parent"])
def test_foreign_keys_and_logical_parents_are_reported_unless_expected(
    tmp_path: Path, document: str
):
    unset = _source(tmp_path, document)
    self_contained = _source(tmp_path, document, external=[])
    expected = _source(tmp_path, document, external=["postgres:.*"])

    emitted = [_emit(source) for source in (unset, self_contained, expected)]

    [(title, _)] = _entries(unset, "warnings")
    assert title == UNDECLARED_ENTITY
    assert _entries(self_contained, "warnings") == _entries(unset, "warnings")
    assert _entries(unset, "infos") == []
    assert _entries(expected, "warnings") == []
    assert emitted[0] == emitted[1] == emitted[2]


def test_the_foreign_keys_to_one_undeclared_dataset_are_one_entry(tmp_path: Path):
    second = f"    - {{name: fk2, sourceFields: [{VISIT_COLUMN}], foreignDataset: {GONE}}}\n"
    source = _source(tmp_path, FOREIGN_KEY + second)

    _emit(source)

    assert _entries(source, "warnings") == [
        (
            UNDECLARED_ENTITY,
            f"DATASET 'db.visit' foreign key 'fk', foreign key 'fk2' references an undeclared dataset {GONE_URN}",
        )
    ]


def test_an_expression_must_match_the_whole_name_and_case(tmp_path: Path):
    source = _source(tmp_path, LINEAGE, external=["postgres:db", r"db\.gone", "postgres:DB.*"])

    _emit(source)

    assert len(_entries(source, "warnings")) == 1


def test_the_platform_instance_is_part_of_the_name(tmp_path: Path):
    document = LINEAGE.replace("db.gone", "db.gone, instance: east")
    source = _source(tmp_path, document, external=[r"postgres:east\.db\.gone"])

    _emit(source)

    assert _entries(source, "warnings") == []


def test_a_name_with_parentheses_can_be_expected(tmp_path: Path):
    document = LINEAGE.replace("db.gone", '"f(x),y"')
    source = _source(tmp_path, document, external=[r"postgres:f\(x\),y"])

    _emit(source)

    assert _entries(source, "warnings") == []


def test_a_dataset_of_another_file_is_declared(tmp_path: Path):
    referring = [
        document.replace("db.visit", f"db.visit{i}")
        for i, document in enumerate((LINEAGE, FOREIGN_KEY, LOGICAL_PARENT))
    ]
    source = _source(tmp_path, *referring, GONE_DATASET, external=[])

    _emit(source)

    assert _entries(source, "warnings") == []


def test_the_logical_dataset_of_a_semantic_model_is_declared(tmp_path: Path):
    model = f"{SEMANTIC_MODEL}datasets: [{{alias: o}}]\n"
    lineage = LINEAGE.replace(GONE, "{platform: dbt, name: sales/orders.o}")
    source = _source(tmp_path, model, lineage, external=[])

    emitted = _emit(source)

    assert "urn:li:dataset:(urn:li:dataPlatform:dbt,sales/orders.o,PROD)" in emitted
    assert _entries(source, "warnings") == []


def test_a_strict_run_lists_the_undeclared_datasets_of_every_document(tmp_path: Path):
    query = "kind: QUERY\nid: q\nstatement: s\nsubjects: [{platform: s3, name: lost}]\n"
    source = _source(tmp_path, LINEAGE, query, external=[], strict=True)
    emitted = []

    with pytest.raises(ConfigurationError) as raised:
        for wu in source.get_workunits_internal():
            emitted.append(wu)

    assert "db.gone" in str(raised.value)
    assert "lost" in str(raised.value)
    assert emitted == []


def test_without_the_setting_one_info_entry_sums_them_up_and_a_strict_run_passes(tmp_path: Path):
    query = (
        "kind: QUERY\nid: q\nstatement: s\n"
        f"subjects: [{{platform: s3, name: lost}}, {{platform: postgres, name: db.a}}, {GONE}]\n"
    )
    source = _source(tmp_path, LINEAGE, query, strict=True)

    _emit(source)

    assert _entries(source, "warnings") == []
    assert _entries(source, "infos") == [
        (SUMMARY, "3 dataset(s) (postgres 2, s3 1), e.g. postgres:db.a, postgres:db.gone, s3:lost")
    ]


def test_an_invalid_expression_is_a_configuration_error():
    with pytest.raises(ValidationError, match=r"(?s)external_datasets.*'postgres:\('"):
        YamlSourceConfig(path=".", external_datasets=["s3:.*", "postgres:("])


@pytest.mark.parametrize("external", [None, []], ids=["unset", "self-contained"])
def test_a_document_reports_each_undeclared_dataset_once(
    tmp_path: Path, external: list[str] | None
):
    document = (
        FOREIGN_KEY
        + f"logicalParent: {GONE}\nupstreamLineage:\n  upstreams: [{{dataset: {GONE}}}]\n"
    )
    source = _source(tmp_path, document, external=external)

    _emit(source)

    assert _entries(source, "warnings") == [
        (
            UNDECLARED_ENTITY,
            "DATASET 'db.visit' logicalParent, foreign key 'fk' references an undeclared dataset "
            f"{GONE_URN}",
        )
    ]
    assert _entries(source, "infos") == []


def test_a_document_that_fails_to_build_still_reports_its_undeclared_datasets(tmp_path: Path):
    document = f"{LOGICAL_PARENT}owners: [{{owner: x, type: 'urn:li:bad'}}]\n"
    source = _source(tmp_path, document, external=[])

    _emit(source)

    assert [title for title, _ in _entries(source, "warnings")] == [
        UNDECLARED_ENTITY,
        "Failed to build entity",
    ]


@pytest.mark.parametrize(
    "document",
    [
        f'{VISIT}description: "{GONE_URN} was replaced by this table"\n',
        f'{VISIT}properties: {{replaces: "{GONE_URN}"}}\n',
        f'kind: MLMODEL\nplatform: mlflow\nname: m\nhyperParameters: {{source: "{GONE_URN}"}}\n',
        f"{VISIT}---\naspectName: DATASET_PROFILE\ndataset: {{platform: postgres, name: db.visit}}\n"
        f'timestampMillis: 1\nfieldProfiles: [{{fieldPath: urn, sampleValues: ["{GONE_URN}"]}}]\n',
        f"{VISIT}---\naspectName: OPERATION\ndataset: {{platform: postgres, name: db.visit}}\n"
        "timestampMillis: 1\noperationType: INSERT\nlastUpdatedTimestamp: 1\n"
        f'customProperties: {{source: "{GONE_URN}"}}\n',
        "aspectName: ASSERTION_RUN_EVENT\nassertionUrn: urn:li:assertion:a\ntimestampMillis: 1\n"
        "runId: r\nasserteeUrn: urn:li:assertion:a\n"
        f'result: {{type: SUCCESS, nativeResults: {{source: "{GONE_URN}"}}}}\n',
    ],
    ids=[
        "description",
        "custom property",
        "hyperparameter",
        "column value",
        "operation",
        "assertion run",
    ],
)
def test_free_text_and_values_are_not_references(tmp_path: Path, document: str):
    source = _source(tmp_path, document, external=[])

    _emit(source)

    assert _entries(source, "warnings") == []
