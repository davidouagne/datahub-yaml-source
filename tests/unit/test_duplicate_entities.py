"""An entity declared by several documents is reported, and none of them is dropped (#256).
Seam: `YamlSource.get_workunits_internal`."""

from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest
import yaml
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.api.workunit import MetadataWorkUnit

from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

FIXTURES = Path(__file__).parents[1] / "integration" / "yaml_source" / "resources"


def _first_fixture_of_each_kind() -> dict[str, dict[str, Any]]:
    documents: dict[str, dict[str, Any]] = {}
    for path in sorted(FIXTURES.rglob("*.yml")):
        for document in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            if document and "kind" in document:
                documents.setdefault(document["kind"], document)
    return documents


DOCUMENT_OF_KIND = _first_fixture_of_each_kind()


def _source(tmp_path: Path, *documents: str, strict: bool = False) -> YamlSource:
    (tmp_path / "documents.yml").write_text("---\n".join(documents), encoding="utf-8")
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=strict
        ),
        PipelineContext(run_id="t"),
    )


def _workunits(source: YamlSource) -> list[MetadataWorkUnit]:
    return list(source.get_workunits_internal())


def _aspects(source: YamlSource, name: str) -> list[Any]:
    return [wu.metadata.aspect for wu in _workunits(source) if wu.metadata.aspectName == name]


def _domain(id_: str, name: str, parent: str | None = None) -> str:
    return f"kind: DOMAIN\nid: '{id_}'\nname: {name}\n" + (
        f"parentDomain: '{parent}'\n" if parent else ""
    )


def test_the_fixtures_hold_every_kind():
    # All the repository's lists but `raw_aspects`.
    assert len(DOCUMENT_OF_KIND) == len(fields(ParsedRepository)) - 1


@pytest.mark.parametrize("with_instance", [False, True], ids=["", "instance"])
@pytest.mark.parametrize("kind", DOCUMENT_OF_KIND)
def test_an_entity_of_any_kind_declared_twice_is_reported_once(
    tmp_path: Path, kind: str, with_instance: bool
):
    document = DOCUMENT_OF_KIND[kind] | ({"instance": "i"} if with_instance else {})
    text = yaml.safe_dump(document)
    source = _source(tmp_path, text, text)

    emitted = {wu.get_urn() for wu in _workunits(source)}

    (duplicate,) = source.report.duplicate_entities
    assert duplicate.startswith(f"{kind} '")
    assert duplicate.endswith("declared by 2 documents")
    if kind != "CONTAINER":
        assert any(f"({urn})" in duplicate for urn in emitted)
    assert source.report.failed_builds == []


@pytest.mark.parametrize(
    ("first", "second", "message"),
    [
        (
            _domain("d", "A"),
            _domain("urn:li:domain:d", "B"),
            "DOMAIN 'urn:li:domain:d' (urn:li:domain:d)",
        ),
        (
            "kind: TAG\nname: t\n",
            "kind: TAG\nname: 'urn:li:tag:t'\n",
            "TAG 'urn:li:tag:t' (urn:li:tag:t)",
        ),
        (
            "kind: CONTAINER\nname: a\nplatform: p\ndatabase: d\nenv: DEV\ninstance: i\n",
            "kind: CONTAINER\nname: b\nplatform: p\ndatabase: d\n",
            "CONTAINER 'b' (platform=p, database=d, schema=None)",
        ),
    ],
    ids=["domain by URN", "tag by URN", "container env and instance"],
)
def test_the_same_urn_written_differently_is_a_duplicate(
    tmp_path: Path, first: str, second: str, message: str
):
    source = _source(tmp_path, first, second)

    _workunits(source)

    assert source.report.document_problems == [f"{message} is declared by 2 documents"]


def _semantic_model(id_: str, *members: str) -> str:
    datasets = "".join(f"  - {member}\n" for member in members)
    return f"kind: SEMANTIC_MODEL\nplatform: dbt\npath: p\nid: {id_}\ndatasets:\n{datasets}"


_LOGICAL_ORDERS = "urn:li:dataset:(urn:li:dataPlatform:dbt,orders,PROD)"


@pytest.mark.parametrize(
    "first",
    [
        _semantic_model("a", "{alias: x, name: orders}"),
        "kind: DATASET\nplatform: dbt\nname: orders\n",
    ],
    ids=["another model", "a dataset document"],
)
def test_a_logical_dataset_that_another_document_declares_is_reported(tmp_path: Path, first: str):
    # Without it, the order of the files would choose what the dataset says, silently.
    source = _source(tmp_path, first, _semantic_model("b", "{alias: y, name: orders}"))

    _workunits(source)

    assert source.report.document_problems == [
        f"logical dataset {_LOGICAL_ORDERS} of SEMANTIC_MODEL 'b' is declared by 2 documents"
    ]


def test_logical_datasets_with_their_own_names_are_not_reported(tmp_path: Path):
    source = _source(
        tmp_path,
        _semantic_model("a", "{alias: x}", "{alias: y}"),
        _semantic_model("b", "{alias: x}", "{alias: y}"),
    )

    _workunits(source)

    assert source.report.document_problems == []


def test_entities_that_differ_are_not_reported(tmp_path: Path):
    source = _source(
        tmp_path,
        "kind: CHART\nplatform: superset\nname: x\ninstance: a\n",
        "kind: CHART\nplatform: superset\nname: x\ninstance: b\n",
        "kind: TAG\nname: x\n",
        _domain("x", "X"),
    )

    _workunits(source)

    assert source.report.document_problems == []


def test_several_raw_aspects_of_one_entity_are_not_reported(tmp_path: Path):
    raw = (
        "aspectName: OPERATION\ndataset: {{platform: postgres, name: t}}\n"
        "timestampMillis: {}\nlastUpdatedTimestamp: 1\noperationType: INSERT\n"
    )
    dataset = "kind: DATASET\nplatform: postgres\nname: t\n"
    source = _source(tmp_path, dataset, raw.format(1), raw.format(2))

    _workunits(source)

    assert source.report.raw_aspects_scanned == 2
    assert source.report.document_problems == []


def test_a_strict_run_lists_every_duplicate_and_the_other_problems(tmp_path: Path):
    source = _source(
        tmp_path,
        _domain("d", "A"),
        _domain("d", "B"),
        "kind: TAG\nname: t\n",
        "kind: TAG\nname: t\n",
        "kind: DATA_PRODUCT\nid: p\nname: P\ntags: [gone]\n",
        strict=True,
    )
    emitted = []

    with pytest.raises(ConfigurationError) as raised:
        for wu in source.get_workunits_internal():
            emitted.append(wu)

    assert emitted == []
    for problem in ("DOMAIN 'd'", "TAG 't'", "undeclared tag 'gone'"):
        assert problem in str(raised.value)


def test_no_domain_document_is_dropped(tmp_path: Path):
    source = _source(
        tmp_path,
        _domain("d", "A") + "displayProperties: {colorHex: '#00FF00'}\n",
        _domain("d", "B"),
    )

    workunits = _workunits(source)

    names = [
        wu.metadata.aspect.name for wu in workunits if wu.metadata.aspectName == "domainProperties"
    ]
    assert names == ["A", "B"]
    assert [wu.metadata.aspectName for wu in workunits].count("displayProperties") == 1
    assert source.report.domains_scanned == 2


def test_no_container_document_is_dropped(tmp_path: Path):
    container = "kind: CONTAINER\nplatform: p\ndatabase: d\n"
    source = _source(tmp_path, container + "name: a\nglossaryTerms: [t]\n", container + "name: b\n")

    workunits = _workunits(source)

    names = [
        wu.metadata.aspect.name
        for wu in workunits
        if wu.metadata.aspectName == "containerProperties"
    ]
    assert names == ["a", "b"]
    assert [wu.metadata.aspectName for wu in workunits].count("glossaryTerms") == 1
    assert source.report.containers_scanned == 2


def test_malformed_documents_each_fail_and_are_not_duplicates(tmp_path: Path):
    source = _source(
        tmp_path,
        "kind: TAG\nname: ''\n",
        "kind: TAG\nname: ''\n",
        "kind: CONTAINER\nplatform: p\nname: a\n",
        "kind: CONTAINER\nplatform: p\nname: b\n",
        _domain("d", "D"),
    )

    workunits = _workunits(source)

    assert len(source.report.failed_builds) == 4
    assert source.report.duplicate_entities == []
    assert {wu.get_urn() for wu in workunits} == {"urn:li:domain:d"}


@pytest.mark.parametrize(
    ("documents", "order"),
    [
        (
            [_domain("c", "C", "p"), _domain("p", "P1"), _domain("p", "P2")],
            ["P1", "P2", "C"],
        ),
        (
            # Only the second document of the child names a parent.
            [_domain("c", "C1"), _domain("c", "C2", "urn:li:domain:p"), _domain("p", "P")],
            ["P", "C1", "C2"],
        ),
        (
            [
                _domain("a", "A1", "b"),
                _domain("b", "B", "a"),
                _domain("a", "A2"),
                _domain("x", "X"),
            ],
            ["X", "A1", "A2", "B"],
        ),
    ],
    ids=["duplicated parent", "duplicated child", "cycle"],
)
def test_parent_domains_come_first(tmp_path: Path, documents: list[str], order: list[str]):
    aspects = _aspects(_source(tmp_path, *documents), "domainProperties")

    assert [aspect.name for aspect in aspects] == order


def test_parent_containers_come_first(tmp_path: Path):
    schema = (
        "kind: CONTAINER\nplatform: p\ndatabase: d\nschema: s\nname: {name}\n"
        "parentContainer: {{platform: p, database: d}}\n"
    )
    database = "kind: CONTAINER\nplatform: p\ndatabase: d\nname: {name}\n"
    source = _source(
        tmp_path,
        schema.format(name="s1"),
        database.format(name="d1"),
        schema.format(name="s2"),
        database.format(name="d2"),
    )

    names = [aspect.name for aspect in _aspects(source, "containerProperties")]

    assert names == ["d1", "d2", "s1", "s2"]


def test_containers_with_an_undeclared_parent_or_in_a_cycle_are_all_emitted(tmp_path: Path):
    container = (
        "kind: CONTAINER\nplatform: p\ndatabase: {name}\nname: {name}\n"
        "parentContainer: {{platform: p, database: {parent}}}\n"
    )
    source = _source(
        tmp_path,
        container.format(name="a", parent="b"),
        container.format(name="b", parent="a"),
        container.format(name="orphan", parent="gone"),
    )

    names = [aspect.name for aspect in _aspects(source, "containerProperties")]

    assert names == ["orphan", "a", "b"]
