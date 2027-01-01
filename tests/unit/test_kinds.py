"""Each `kind` is declared once, in emission order (#253).

Seams: `YamlSource.get_workunits_internal` for what is emitted and counted, and `KINDS`
for the few lists still written by hand, which mypy needs.
"""

from dataclasses import fields
from pathlib import Path
from typing import Any, get_args, get_type_hints

import yaml
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.kinds import ENTITY_KINDS, KINDS
from datahub_yaml_source.models import EntityDoc
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig
from datahub_yaml_source.yaml_source_report import YamlSourceReport

FIXTURES = Path(__file__).parents[1] / "integration" / "yaml_source" / "resources"

# In emission order, parents before children. The golden test can't check this: in CI it
# ignores order.
COUNTER_OF_KIND = {
    "DATA_PLATFORM": "platforms_scanned",
    "TAG": "tags_scanned",
    "GLOSSARY_NODE": "glossary_nodes_scanned",
    "GLOSSARY_TERM": "glossary_terms_scanned",
    "STRUCTURED_PROPERTY": "structured_properties_scanned",
    "DOMAIN": "domains_scanned",
    "APPLICATION": "applications_scanned",
    "CONTAINER": "containers_scanned",
    "DATASET": "datasets_scanned",
    "CHART": "charts_scanned",
    "DASHBOARD": "dashboards_scanned",
    "QUERY": "queries_scanned",
    "INCIDENT": "incidents_scanned",
    "DOCUMENT": "documents_scanned",
    "MLFEATURE": "ml_features_scanned",
    "MLPRIMARY_KEY": "ml_primary_keys_scanned",
    "MLFEATURE_TABLE": "ml_feature_tables_scanned",
    "MLMODEL_GROUP": "ml_model_groups_scanned",
    "MLMODEL": "ml_models_scanned",
    "SEMANTIC_MODEL": "semantic_models_scanned",
    "METRIC": "metrics_scanned",
    "REPOSITORY": "repositories_scanned",
    "API": "apis_scanned",
    "AGENT_SKILL": "agent_skills_scanned",
    "AI_AGENT": "ai_agents_scanned",
    "SERVICE": "services_scanned",
    "DATA_PRODUCT": "data_products_scanned",
    "DATA_FLOW": "data_flows_scanned",
    "DATA_JOB": "data_jobs_scanned",
    "DATA_PROCESS_INSTANCE": "data_process_instances_scanned",
    "ASSERTION": "assertions_scanned",
    "RAW_ASPECT": "raw_aspects_scanned",
}


def _first_fixture_of_each_kind() -> dict[str, dict[str, Any]]:
    documents: dict[str, dict[str, Any]] = {}
    for path in sorted(FIXTURES.rglob("*.yml")):
        for document in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            if document:
                documents.setdefault(document.get("kind", "RAW_ASPECT"), document)
    return documents


def test_every_kind_is_emitted_and_counted_in_order(tmp_path: Path):
    documents = _first_fixture_of_each_kind()
    # Written in reverse, so that the order can only come from the source.
    text = "---\n".join(yaml.safe_dump(documents[kind]) for kind in reversed(COUNTER_OF_KIND))
    (tmp_path / "documents.yml").write_text(text, encoding="utf-8")
    source = YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=False
        ),
        PipelineContext(run_id="t"),
    )

    # A kind is counted just before its first work unit: a kind that emits nothing would
    # show up together with the next one.
    emitted: list[set[str]] = []
    seen: set[str] = set()
    for _ in source.get_workunits_internal():
        counted = {kind for kind, name in COUNTER_OF_KIND.items() if getattr(source.report, name)}
        if counted != seen:
            emitted.append(counted - seen)
            seen = counted

    assert emitted == [{kind} for kind in COUNTER_OF_KIND]
    assert {getattr(source.report, name) for name in COUNTER_OF_KIND.values()} == {1}
    assert source.report.failed_builds == []


def test_each_kind_is_declared_with_its_counter_in_emission_order():
    assert [(kind.name, kind.counter) for kind in KINDS] == list(COUNTER_OF_KIND.items())


def test_each_kind_has_the_model_of_that_kind():
    for kind in ENTITY_KINDS:
        assert get_args(kind.model.model_fields["kind"].annotation) == (kind.name,)


def test_the_entity_doc_union_matches_the_declaration():
    assert set(get_args(EntityDoc)) == {kind.model for kind in ENTITY_KINDS}


def test_the_lists_of_the_repository_match_the_declaration():
    assert get_type_hints(ParsedRepository) == {kind.documents: list[kind.model] for kind in KINDS}


def test_the_counters_of_the_report_match_the_declaration():
    counters = {f.name for f in fields(YamlSourceReport) if f.name.endswith("_scanned")}
    assert counters - {"files_scanned"} == {kind.counter for kind in KINDS}
