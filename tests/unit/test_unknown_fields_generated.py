"""An unknown key inserted anywhere in a valid document, outside its Free-form zones, is
always reported with its path (#291, VLD-002). Seam: `load_repository`."""

from collections.abc import Iterator
from typing import Any

import pytest
import yaml
from generated_documents import EVERY_MODEL, InMemoryFiles, documents
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import (
    FileScanned,
    LoadingFinding,
    UnknownFields,
    UnusedFields,
)

# Written out, not imported: the test must not follow a change of the list by mistake.
FREE_FORM_ZONES = {
    "properties",
    "hyperParameters",
    "customHeaders",
    "structuredProperties",
    "customProperties",
    "nativeResults",
}

TEXT = st.sampled_from(["a", "b.c", "1.10", "no"])
SCALARS: dict[Any, st.SearchStrategy] = {
    str: TEXT,
    int: st.integers(0, 9),
    float: st.sampled_from([0.5, 1.0]),
    bool: st.booleans(),
    type(None): st.none(),
    Any: TEXT | st.integers(0, 9),
}


# No field starts with `x_`.
UNKNOWN_KEYS = st.from_regex(r"x_[A-Za-z0-9_-]{0,8}", fullmatch=True)


def _checked_mappings(document: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Every mapping of `document` outside its free-form zones, with the prefix of its keys."""

    def walk(prefix: str, mapping: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
        yield prefix, mapping
        for key, value in mapping.items():
            # The `properties` of an assertion have a model.
            if key in FREE_FORM_ZONES and mapping.get("kind") != "ASSERTION":
                continue
            if isinstance(value, dict):
                yield from walk(f"{prefix}{key}.", value)
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    if isinstance(item, dict):
                        yield from walk(f"{prefix}{key}[{i}].", item)

    return list(walk("", document))


def _findings(document: dict[str, Any]) -> list[LoadingFinding]:
    """Without the fields that an assertion doesn't use: a generated one has some."""
    findings: list[LoadingFinding] = []
    load_repository(
        [InMemoryFiles([("a.yml", yaml.safe_dump(document).encode())])], findings.append
    )
    return [f for f in findings if not isinstance(f, FileScanned | UnusedFields)]


@pytest.mark.parametrize("model", EVERY_MODEL)
@settings(
    deadline=None,
    max_examples=40,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
@given(data=st.data())
def test_an_unknown_key_inserted_anywhere_is_reported_with_its_path(
    model: type[BaseModel], data: st.DataObject
):
    document = data.draw(documents(model, SCALARS))
    assert _findings(document) == []

    # One in every mapping: a random place would seldom be a deep one.
    expected = []
    for prefix, mapping in _checked_mappings(document):
        key = data.draw(UNKNOWN_KEYS)
        mapping[key] = data.draw(TEXT | st.just({"nested": 1}))
        expected.append(f"{prefix}{key}")

    [finding] = _findings(document)
    assert isinstance(finding, UnknownFields)
    assert sorted(finding.paths) == sorted(expected)
