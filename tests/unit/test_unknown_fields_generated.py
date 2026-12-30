"""An unknown key inserted anywhere in a valid document, outside its Free-form zones, is
always reported with its path (#291, VLD-002). Seam: `load_repository`."""

import types
from collections.abc import Iterator
from typing import Annotated, Any, Literal, Union, get_args, get_origin

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, BeforeValidator

from datahub_yaml_source.kinds import ENTITY_KINDS
from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import FileScanned, LoadingFinding, UnknownFields
from datahub_yaml_source.models import DatasetRef
from datahub_yaml_source.path_entries import FileListing, PathEntry

# Written out, not imported: the test must not follow a change of the list by mistake.
FREE_FORM_ZONES = {"properties", "hyperParameters", "customHeaders", "structuredProperties"}

TEXT = st.sampled_from(["a", "b.c", "1.10", "no"])
SCALARS: dict[Any, st.SearchStrategy] = {
    str: TEXT,
    int: st.integers(0, 9),
    float: st.sampled_from([0.5, 1.0]),
    bool: st.booleans(),
    type(None): st.none(),
    Any: TEXT | st.integers(0, 9),
}


def _values(annotation: Any) -> st.SearchStrategy:
    """YAML values that `annotation` accepts."""
    if annotation in SCALARS:
        return SCALARS[annotation]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return _documents(annotation)
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        inner, *metadata = args
        if any(isinstance(m, BeforeValidator) for m in metadata):  # One item for a list.
            return _values(inner) | _values(get_args(inner)[0])
        return _values(inner)
    if origin is Literal:
        return st.sampled_from(args)
    if origin is list:
        return st.lists(_values(args[0]), max_size=2)
    if origin is dict:
        return st.dictionaries(TEXT, _values(args[1]), max_size=2)
    if origin in (Union, types.UnionType):
        return st.one_of([_values(arg) for arg in args])
    raise NotImplementedError(annotation)


def _documents(model: type[BaseModel]) -> st.SearchStrategy[dict[str, Any]]:
    required, optional = {}, {}
    for name, info in model.model_fields.items():
        target = required if info.is_required() else optional
        target[info.alias or name] = st.deferred(lambda a=info.annotation: _values(a))
    return st.fixed_dictionaries(required, optional=optional)


# No field starts with `x_`.
UNKNOWN_KEYS = st.from_regex(r"x_[A-Za-z0-9_-]{0,8}", fullmatch=True)

RAW_ASPECTS = st.fixed_dictionaries(
    {
        "aspectName": st.just("DATASET_PROFILE"),
        "dataset": _documents(DatasetRef),
        "rowCount": st.integers(0, 9),
        "fieldProfiles": st.just([{"fieldPath": "id"}]),
    }
)


def _checked_mappings(document: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Every mapping of `document` outside its free-form zones, with the prefix of its keys."""
    if "aspectName" in document:  # The rest is the payload.
        return [("dataset.", document["dataset"])]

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


class _InMemoryEntry(PathEntry):
    def __init__(self, text: str) -> None:
        super().__init__("memory")
        self._text = text

    def check(self) -> None: ...

    def list_files(self) -> FileListing:
        return FileListing(["a.yml"], [])

    def read(self, uri: str, max_bytes: int | None) -> bytes:
        return self._text.encode()


def _findings(document: dict[str, Any]) -> list[LoadingFinding]:
    findings: list[LoadingFinding] = []
    load_repository([_InMemoryEntry(yaml.safe_dump(document))], findings.append)
    return [f for f in findings if not isinstance(f, FileScanned)]


@pytest.mark.parametrize(
    "documents",
    [
        *(pytest.param(_documents(kind.model), id=kind.name) for kind in ENTITY_KINDS),
        pytest.param(RAW_ASPECTS, id="raw aspect"),
    ],
)
@settings(
    deadline=None,
    max_examples=40,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
@given(data=st.data())
def test_an_unknown_key_inserted_anywhere_is_reported_with_its_path(
    documents: st.SearchStrategy[dict[str, Any]], data: st.DataObject
):
    document = data.draw(documents)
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
