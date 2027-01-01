"""Whatever the document, a normal run finishes, and the document is emitted or reported
(#299, VLD-003). Seam: `YamlSource.get_workunits`."""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from datahub.ingestion.api.common import PipelineContext
from generated_documents import EVERY_MODEL, documents
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

# Written to the file as an integer that Python, and Hypothesis, refuse to show in decimal.
HUGE = 2**71
LONE_SURROGATE = "\ud800"  # Text that no encoding can write.


class _Dumper(yaml.SafeDumper):
    """Writes `HUGE`."""


def _integer(dumper: yaml.SafeDumper, value: int) -> yaml.Node:
    written = hex(16**5000) if value == HUGE else str(value)
    return dumper.represent_scalar("tag:yaml.org,2002:int", written)


_Dumper.add_representer(int, _integer)

TEXT = st.sampled_from(
    [
        "a",
        "",
        " ",
        "é,(",
        "\x07",
        LONE_SURROGATE,
        "1.10",
        "urn:li:tag:t",
        "urn:li:dataset:x",
        "urn:li:corpuser:u",
    ]
)
INTEGERS = st.sampled_from([0, 1, -1, 2**31, 2**63, 2**70, HUGE])
NUMBERS = st.sampled_from([0.5, -1.0, 1e308, float("inf"), float("nan")])
ANYTHING = TEXT | INTEGERS | NUMBERS | st.booleans() | st.none()
SCALARS: dict[Any, st.SearchStrategy] = {
    str: TEXT,
    int: INTEGERS,
    float: NUMBERS,
    bool: st.booleans(),
    type(None): st.none(),
    Any: ANYTHING,
}
# What a field may hold instead of what its model accepts.
MISPLACED = st.recursive(
    ANYTHING,
    lambda inner: st.lists(inner, max_size=2) | st.dictionaries(TEXT, inner, max_size=2),
    max_leaves=4,
)

NEIGHBOR = "urn:li:tag:neighbor"


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("tree")
    (path / "neighbor.yml").write_text("kind: TAG\nname: neighbor\n")
    return path


@pytest.mark.parametrize("model", EVERY_MODEL)
@settings(
    deadline=None,
    max_examples=20,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
@given(data=st.data())
def test_a_run_finishes_and_the_document_is_emitted_or_reported(
    tree: Path, model: type[BaseModel], data: st.DataObject
):
    document = data.draw(documents(model, SCALARS))
    if data.draw(st.booleans()):
        document[data.draw(st.sampled_from(sorted(document)))] = data.draw(MISPLACED)
    _run(tree, document)


@pytest.mark.parametrize(
    "document",
    [
        {"kind": HUGE},
        {"aspectName": HUGE},
        {"kind": "TAG", "name": LONE_SURROGATE},
        {"kind": "DOMAIN", "id": "d", "name": "D", "structuredProperties": {"p": HUGE}},
    ],
    ids=["huge kind", "huge aspectName", "name no encoding can write", "huge property"],
)
def test_a_value_that_python_cannot_write_fails_its_document_only(
    tree: Path, document: dict[str, Any]
):
    assert _run(tree, document) == {NEIGHBOR}


def _run(tree: Path, document: dict[str, Any]) -> set[str]:
    """Check a run on `document` and its neighbor, and return the entities emitted."""
    text = yaml.dump(document, Dumper=_Dumper)
    (tree / "document.yml").write_text(text, encoding="utf-8")
    source = YamlSource(
        YamlSourceConfig(
            path=str(tree), check_credentials=False, fail_on_unresolved_reference=False
        ),
        PipelineContext(run_id="t"),
    )

    workunits = list(source.get_workunits())

    for wu in workunits:
        sent = wu.metadata.to_obj()  # What a sink does. Raises on an invalid aspect.
        json.loads(sent["aspect"]["value"], parse_constant=pytest.fail)  # Such as NaN.
    emitted = {wu.get_urn() for wu in workunits}
    assert NEIGHBOR in emitted
    assert emitted != {NEIGHBOR} or source.report.document_problems
    return emitted
