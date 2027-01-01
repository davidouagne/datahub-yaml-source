"""A document that fails to build emits nothing (#250). Seam: `YamlSource.get_workunits_internal`."""

from pathlib import Path

import pytest
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

# Each one fails on an aspect that comes after its first ones.
FAILS_AFTER_ITS_FIRST_ASPECT = {
    "application": "kind: APPLICATION\nid: broken\nname: Broken\ntags: ['']\n",
    "domain": ("kind: DOMAIN\nid: broken\nname: Broken\nstructuredProperties:\n  '': x\n"),
}


def _source(tmp_path: Path, *documents: str) -> YamlSource:
    (tmp_path / "documents.yml").write_text("---\n".join(documents))
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path), check_credentials=False, fail_on_unresolved_reference=False
        ),
        PipelineContext(run_id="t"),
    )


def _emitted(source: YamlSource) -> list[str]:
    """The URN of each work unit, without consecutive repeats."""
    urns = [wu.get_urn() for wu in source.get_workunits_internal()]
    return [urn for i, urn in enumerate(urns) if i == 0 or urns[i - 1] != urn]


@pytest.mark.parametrize("kind", FAILS_AFTER_ITS_FIRST_ASPECT)
def test_a_document_that_fails_to_build_emits_nothing(tmp_path: Path, kind: str):
    valid = [f"kind: {kind.upper()}\nid: {name}\nname: {name}\n" for name in ("first", "last")]
    source = _source(tmp_path, valid[0], FAILS_AFTER_ITS_FIRST_ASPECT[kind], valid[1])

    assert _emitted(source) == [f"urn:li:{kind}:first", f"urn:li:{kind}:last"]
    (failure,) = source.report.failed_builds
    assert "'broken'" in failure


def test_an_undeclared_reference_is_still_reported_when_the_build_then_fails(tmp_path: Path):
    source = _source(
        tmp_path, "kind: APPLICATION\nid: broken\nname: Broken\ntags: [undeclared, '']\n"
    )

    assert _emitted(source) == []
    assert any("undeclared" in reference for reference in source.report.dangling_references)
    assert len(source.report.failed_builds) == 1


def test_documents_are_built_one_at_a_time(tmp_path: Path):
    source = _source(tmp_path, "kind: TAG\nname: a\n", "kind: TAG\nname: b\n")

    next(iter(source.get_workunits_internal()))

    assert source.report.tags_scanned == 1
