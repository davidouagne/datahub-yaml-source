"""A dashboard links to the URN its charts and dashboards are emitted under (#271).
Seam: `YamlSource.get_workunits_internal`."""

from pathlib import Path

import pytest
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig


@pytest.mark.parametrize(
    ("declared", "reference", "urn_key"),
    [
        ("name: x\ninstance: i\n", "name: x, instance: i", "(superset,i.x)"),
        ("name: x\ninstance: i\n", "name: i.x", "(superset,i.x)"),
        ("name: x\n", "name: x", "(superset,x)"),
        ("name: 'a,b'\ninstance: i\n", "name: 'a,b', instance: i", "(superset,i.a%2Cb)"),
    ],
    ids=["instance", "instance in the name", "no instance", "encoded name"],
)
@pytest.mark.parametrize(
    ("kind", "field", "edges"),
    [("CHART", "charts", "chartEdges"), ("DASHBOARD", "dashboards", "dashboards")],
)
def test_a_dashboard_links_to_the_entity_it_references(
    tmp_path: Path, kind: str, field: str, edges: str, declared: str, reference: str, urn_key: str
):
    (tmp_path / "documents.yml").write_text(
        f"kind: {kind}\nplatform: superset\n{declared}---\n"
        "kind: DASHBOARD\nplatform: superset\nname: main\n"
        f"{field}: [{{platform: superset, {reference}}}]\n"
    )
    source = YamlSource(
        YamlSourceConfig(path=str(tmp_path), check_credentials=False),
        PipelineContext(run_id="t"),
    )

    workunits = list(source.get_workunits_internal())

    (links,) = [
        [edge.destinationUrn for edge in getattr(wu.metadata.aspect, edges)]
        for wu in workunits
        if wu.metadata.aspectName == "dashboardInfo"
        and wu.get_urn() == "urn:li:dashboard:(superset,main)"
    ]
    assert links == [f"urn:li:{kind.lower()}:{urn_key}"]
    assert links[0] in {wu.get_urn() for wu in workunits}
