"""A document whose URN can't be computed fails alone, whatever the recipe (#267, #270).
Seam: `YamlSource.get_workunits_internal`."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.run.pipeline_config import PipelineConfig

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

DEFERRED_ASPECTS_WARNING = "Deferred aspects through an asynchronous sink"

VALID = "kind: TAG\nname: ok\n---\nkind: DATASET\nplatform: postgres\nname: ok\n"
VALID_URNS = {"urn:li:tag:ok", "urn:li:dataset:(urn:li:dataPlatform:postgres,ok,PROD)"}

# document -> how the report names it
PROPERTIES = {
    "definition": (
        "kind: STRUCTURED_PROPERTY\nqualifiedName: ''\nvalueType: string\nentityTypes: [dataset]\n",
        "STRUCTURED_PROPERTY ''",
    ),
    "assignment": (
        "kind: DOMAIN\nid: bad\nname: Bad\nstructuredProperties: {'': x}\n",
        "DOMAIN 'bad'",
    ),
    "column assignment": (
        "kind: DATASET\nplatform: postgres\nname: bad\nschema:\n  fields:\n"
        "    - {fieldPath: id, type: string, structuredProperties: {'': x}}\n",
        "DATASET 'bad'",
    ),
}
SEMANTIC_MODEL = "kind: SEMANTIC_MODEL\npath: p\nid: bad\ndisplayName: Bad\n"
DATASETS = {
    "name": ("kind: DATASET\nplatform: postgres\nname: ''\n", "DATASET ''"),
    "platform": ("kind: DATASET\nplatform: ''\nname: bad\n", "DATASET 'bad'"),
    "env": ("kind: DATASET\nplatform: postgres\nname: bad\nenv: ''\n", "DATASET 'bad'"),
    "semantic model platform": (
        SEMANTIC_MODEL + "platform: ''\ndatasets: [{alias: a}]\n",
        "SEMANTIC_MODEL 'bad'",
    ),
    "logical dataset env": (
        SEMANTIC_MODEL + "platform: dbt\ndatasets: [{alias: a}, {alias: b, env: ''}]\n",
        "SEMANTIC_MODEL 'bad'",
    ),
}
MALFORMED = PROPERTIES | DATASETS


def _source(
    tmp_path: Path,
    *documents: str,
    rest_sink: bool = False,
    strict: bool = False,
    release: str | None = None,
) -> YamlSource:
    """`rest_sink`: `datahub-rest` in its default mode, which may reorder writes; with no
    graph, the run makes no Commit wait."""
    (tmp_path / "documents.yml").write_text("---\n".join(documents))
    pipeline = {
        "source": {"type": "yaml", "config": {}},
        "sink": {"type": "datahub-rest", "config": {"server": "http://x"}},
    }
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path),
            check_credentials=False,
            fail_on_unresolved_reference=strict,
            release_version=release,
        ),
        PipelineContext(
            run_id="t",
            pipeline_config=PipelineConfig.model_validate(pipeline) if rest_sink else None,
        ),
    )


def _emitted(source: YamlSource) -> set[str]:
    return {wu.get_urn() for wu in source.get_workunits_internal()}


def _warnings(source: YamlSource) -> list[tuple[str, list[str]]]:
    return [(w.title or "", list(w.context)) for w in source.get_report().warnings]


@pytest.mark.parametrize("case", MALFORMED)
def test_a_malformed_name_fails_only_its_own_document(tmp_path: Path, case: str):
    document, name = MALFORMED[case]
    source = _source(tmp_path, document, VALID)
    through_rest = _source(tmp_path, document, VALID, rest_sink=True)

    assert _emitted(source) == _emitted(through_rest) == VALID_URNS
    (failure,) = source.report.failed_builds
    assert failure.startswith(name)
    # The check of the sink adds no report of its own.
    assert _warnings(through_rest) == _warnings(source)


@pytest.mark.parametrize("case", MALFORMED)
def test_a_strict_run_lists_the_document(tmp_path: Path, case: str):
    document, name = MALFORMED[case]
    source = _source(tmp_path, document, VALID, rest_sink=True, strict=True)

    with pytest.raises(ConfigurationError, match=name):
        _emitted(source)


@pytest.mark.parametrize("case", DATASETS)
def test_a_release_run_still_freezes_the_valid_datasets(tmp_path: Path, case: str):
    document, name = DATASETS[case]
    source = _source(tmp_path, document, VALID, release="1.0.0")

    emitted = _emitted(source)

    assert "urn:li:dataset:(urn:li:dataPlatform:postgres,ok@1.0.0,PROD)" in emitted
    assert not any("bad" in urn for urn in emitted)
    ((title, (context,)),) = _warnings(source)
    assert title == "Failed to build entity"
    assert context.startswith(name)


@pytest.mark.parametrize("case", PROPERTIES)
def test_the_sink_warning_still_lists_the_valid_properties(tmp_path: Path, case: str):
    source = _source(
        tmp_path,
        PROPERTIES[case][0],
        "kind: STRUCTURED_PROPERTY\nqualifiedName: basis\nvalueType: string\n"
        "entityTypes: [domain]\n",
        "kind: DOMAIN\nid: d\nname: D\nstructuredProperties: {basis: x}\n",
        rest_sink=True,
    )

    _emitted(source)

    (context,) = [
        context for title, (context,) in _warnings(source) if title == DEFERRED_ASPECTS_WARNING
    ]
    assert context.endswith("; properties defined and assigned: basis")
