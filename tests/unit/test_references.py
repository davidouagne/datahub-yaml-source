"""References are compared by URN, however they are written (#249).
Seam: `YamlSource.get_workunits_internal`."""

import json
from pathlib import Path

import pytest
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

# reference -> (declaration of `{id}`, document referring to `{ref}`, URN prefix,
# what the message calls the reference)
REFERENCES = {
    "tag": (
        "kind: TAG\nname: '{id}'\n",
        "kind: DATA_PRODUCT\nid: p\nname: P\ntags: ['{ref}']\n",
        "urn:li:tag:",
        "DATA_PRODUCT 'p' references undeclared tag",
    ),
    "tag, SDK kind": (
        "kind: TAG\nname: '{id}'\n",
        "kind: DATASET\nplatform: postgres\nname: t\ntags: ['{ref}']\n",
        "urn:li:tag:",
        "DATASET 't' references undeclared tag",
    ),
    "glossary term": (
        "kind: GLOSSARY_TERM\nid: '{id}'\nname: X\n",
        "kind: DATA_PRODUCT\nid: p\nname: P\nglossaryTerms: ['{ref}']\n",
        "urn:li:glossaryTerm:",
        "DATA_PRODUCT 'p' references undeclared glossaryTerm",
    ),
    "glossary term, SDK kind": (
        "kind: GLOSSARY_TERM\nid: '{id}'\nname: X\n",
        "kind: DATASET\nplatform: postgres\nname: t\nglossaryTerms: ['{ref}']\n",
        "urn:li:glossaryTerm:",
        "DATASET 't' references undeclared glossaryTerm",
    ),
    "related term": (
        "kind: GLOSSARY_TERM\nid: '{id}'\nname: X\n",
        "kind: GLOSSARY_TERM\nid: t\nname: T\nglossaryRelatedTerms:\n  relatedTerms: ['{ref}']\n",
        "urn:li:glossaryTerm:",
        "GLOSSARY_TERM 't' references undeclared glossaryRelatedTerms.relatedTerms",
    ),
    "parent node of a node": (
        "kind: GLOSSARY_NODE\nid: '{id}'\nname: X\n",
        "kind: GLOSSARY_NODE\nid: n\nname: N\nparentNode: '{ref}'\n",
        "urn:li:glossaryNode:",
        "GLOSSARY_NODE 'n' references undeclared parentNode",
    ),
    "parent node of a term": (
        "kind: GLOSSARY_NODE\nid: '{id}'\nname: X\n",
        "kind: GLOSSARY_TERM\nid: t\nname: T\nparentNode: '{ref}'\n",
        "urn:li:glossaryNode:",
        "GLOSSARY_TERM 't' references undeclared parentNode",
    ),
    "domain": (
        "kind: DOMAIN\nid: '{id}'\nname: X\n",
        "kind: DATA_PRODUCT\nid: p\nname: P\ndomains: '{ref}'\n",
        "urn:li:domain:",
        "DATA_PRODUCT 'p' references undeclared domain",
    ),
    "domain, SDK kind": (
        "kind: DOMAIN\nid: '{id}'\nname: X\n",
        "kind: DATASET\nplatform: postgres\nname: t\ndomains: '{ref}'\n",
        "urn:li:domain:",
        "DATASET 't' references undeclared domain",
    ),
    "domain of a container": (
        "kind: DOMAIN\nid: '{id}'\nname: X\n",
        "kind: CONTAINER\nplatform: postgres\ndatabase: d\nname: D\ndomains: '{ref}'\n",
        "urn:li:domain:",
        "CONTAINER 'D' references undeclared domain",
    ),
    "parent domain": (
        "kind: DOMAIN\nid: '{id}'\nname: X\n",
        "kind: DOMAIN\nid: c\nname: C\nparentDomain: '{ref}'\n",
        "urn:li:domain:",
        "DOMAIN 'c' references undeclared parentDomain",
    ),
    "application": (
        "kind: APPLICATION\nid: '{id}'\nname: X\n",
        "kind: DATA_PRODUCT\nid: p\nname: P\napplications: ['{ref}']\n",
        "urn:li:application:",
        "DATA_PRODUCT 'p' references undeclared application",
    ),
    "structured property": (
        "kind: STRUCTURED_PROPERTY\nqualifiedName: '{id}'\nvalueType: string\nentityTypes: [dataset]\n",
        "kind: DATA_PRODUCT\nid: p\nname: P\nstructuredProperties:\n  '{ref}': v\n",
        "urn:li:structuredProperty:",
        "DATA_PRODUCT 'p' references undeclared structuredProperty",
    ),
}


def _source(tmp_path: Path, *documents: str) -> YamlSource:
    (tmp_path / "documents.yml").write_text("---\n".join(documents))
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=False
        ),
        PipelineContext(run_id="t"),
    )


def _emit(source: YamlSource) -> list[tuple[str, str]]:
    """The URN and the aspect, as JSON, of each work unit."""
    return [
        (wu.get_urn(), json.dumps(wu.metadata.aspect.to_obj()))
        for wu in source.get_workunits_internal()
    ]


def _refers_to(emitted: list[tuple[str, str]], urn: str) -> bool:
    return any(entity != urn and f'"{urn}"' in aspect for entity, aspect in emitted)


@pytest.mark.parametrize(
    ("declared_by_urn", "referenced_by_urn"),
    [(False, True), (True, False), (True, True), (False, False)],
    ids=["URN to name", "name to URN", "URN to URN", "name to name"],
)
@pytest.mark.parametrize("reference", REFERENCES)
def test_a_declared_entity_is_not_reported(
    tmp_path: Path, reference: str, declared_by_urn: bool, referenced_by_urn: bool
):
    declaration, referring, prefix, _ = REFERENCES[reference]
    source = _source(
        tmp_path,
        declaration.format(id=f"{prefix}x" if declared_by_urn else "x"),
        referring.format(ref=f"{prefix}x" if referenced_by_urn else "x"),
    )

    emitted = _emit(source)

    assert list(source.report.document_problems) == []
    assert _refers_to(emitted, f"{prefix}x")


@pytest.mark.parametrize("by_urn", [True, False], ids=["URN", "name"])
@pytest.mark.parametrize("reference", REFERENCES)
def test_an_undeclared_entity_is_reported_once_as_written_and_emitted(
    tmp_path: Path, reference: str, by_urn: bool
):
    _, referring, prefix, message = REFERENCES[reference]
    written = f"{prefix}gone" if by_urn else "gone"
    source = _source(tmp_path, referring.format(ref=written))

    emitted = _emit(source)

    assert source.report.document_problems == [f"{message} '{written}'"]
    assert _refers_to(emitted, f"{prefix}gone")


def test_a_parent_domain_written_as_a_urn_is_emitted_before_its_child(tmp_path: Path):
    source = _source(
        tmp_path,
        "kind: DOMAIN\nid: child\nname: Child\nparentDomain: urn:li:domain:parent\n",
        "kind: DOMAIN\nid: parent\nname: Parent\n",
    )

    urns = [urn for urn, _ in _emit(source)]

    assert list(dict.fromkeys(urns)) == ["urn:li:domain:parent", "urn:li:domain:child"]


_CONTAINER = "container: {platform: postgres, database: gone, schema: public}\n"

# document referring to an undeclared container -> the start of its message
UNDECLARED_CONTAINERS = {
    "dataset": (
        "kind: DATASET\nplatform: postgres\nname: x\n" + _CONTAINER,
        "DATASET 'x' references an undeclared container",
    ),
    "chart": (
        "kind: CHART\nplatform: superset\nname: x\n" + _CONTAINER,
        "CHART 'x' references an undeclared container",
    ),
    "dashboard": (
        "kind: DASHBOARD\nplatform: superset\nname: x\n" + _CONTAINER,
        "DASHBOARD 'x' references an undeclared container",
    ),
    "data flow": (
        "kind: DATA_FLOW\norchestrator: airflow\nflowId: x\ncluster: PROD\nname: X\n" + _CONTAINER,
        "DATA_FLOW 'x' references an undeclared container",
    ),
    "data job": (
        "kind: DATA_JOB\njobId: x\nname: X\n"
        "dataFlow: {orchestrator: airflow, flowId: f, cluster: PROD}\n" + _CONTAINER,
        "DATA_JOB 'x' references an undeclared container",
    ),
    "model group": (
        "kind: MLMODEL_GROUP\nplatform: mlflow\nname: x\n" + _CONTAINER,
        "MLMODEL_GROUP 'x' references an undeclared container",
    ),
    "model": (
        "kind: MLMODEL\nplatform: mlflow\nname: x\n" + _CONTAINER,
        "MLMODEL 'x' references an undeclared container",
    ),
    "parent container": (
        "kind: CONTAINER\nplatform: postgres\ndatabase: d\nname: x\n"
        "parentContainer: {platform: postgres, database: gone, schema: public}\n",
        "CONTAINER 'x' references an undeclared parentContainer",
    ),
}


@pytest.mark.parametrize("kind", UNDECLARED_CONTAINERS)
def test_an_undeclared_container_is_identified(tmp_path: Path, kind: str):
    document, message = UNDECLARED_CONTAINERS[kind]
    source = _source(tmp_path, document)

    emitted = _emit(source)

    assert source.report.document_problems == [
        f"{message} (platform=postgres, database=gone, schema=public)"
    ]
    assert any("urn:li:container:" in aspect for _, aspect in emitted)


@pytest.mark.parametrize(
    ("malformed", "failure"),
    [
        ("kind: TAG\nname: ''\n", "TAG ''"),
        ("kind: GLOSSARY_NODE\nid: ''\nname: X\n", "GLOSSARY_NODE ''"),
        ("kind: APPLICATION\nid: ''\nname: X\n", "APPLICATION ''"),
        ("kind: CONTAINER\nplatform: postgres\nname: broken\n", "CONTAINER 'broken'"),
    ],
    ids=["tag", "glossary node", "application", "container"],
)
def test_a_malformed_declaration_fails_only_its_own_document(
    tmp_path: Path, malformed: str, failure: str
):
    source = _source(
        tmp_path,
        malformed,
        "kind: TAG\nname: pii\n",
        "kind: CONTAINER\nplatform: postgres\ndatabase: d\nname: D\n",
        "kind: DATASET\nplatform: postgres\nname: t\ntags: ['urn:li:tag:pii']\n"
        "container: {platform: postgres, database: d}\n",
    )

    urns = [urn for urn, _ in _emit(source)]

    (problem,) = source.report.document_problems
    assert problem.startswith(failure)
    assert "urn:li:tag:pii" in urns
    assert "urn:li:dataset:(urn:li:dataPlatform:postgres,t,PROD)" in urns
