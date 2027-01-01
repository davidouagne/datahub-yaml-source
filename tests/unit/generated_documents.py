"""Documents generated from the models, and files in memory to load them from."""

import types
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal, Union, get_args, get_origin

import pytest
from annotated_types import Ge
from hypothesis import strategies as st
from pydantic import BaseModel, BeforeValidator
from pydantic.fields import FieldInfo

from datahub_yaml_source.kinds import ENTITY_KINDS
from datahub_yaml_source.models import RAW_ASPECT_MODELS, DefinitionVersion
from datahub_yaml_source.path_entries import FileListing, PathEntry

Scalars = Mapping[Any, st.SearchStrategy]  # By type: what a scalar of it may be.

EVERY_MODEL = [
    *(pytest.param(kind.model, id=kind.name) for kind in ENTITY_KINDS),
    *(pytest.param(model, id=name) for name, model in RAW_ASPECT_MODELS.items()),
]


def _values(annotation: Any, scalars: Scalars) -> st.SearchStrategy:
    """YAML values that `annotation` accepts."""
    if annotation in scalars:
        return scalars[annotation]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return documents(annotation, scalars)
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        inner, *metadata = args
        if any(isinstance(m, BeforeValidator) for m in metadata):  # One item for a list.
            return _values(inner, scalars) | _values(get_args(inner)[0], scalars)
        return _values(inner, scalars)
    if origin is Literal:
        return st.sampled_from(args)
    if origin is list:
        return st.lists(_values(args[0], scalars), max_size=2)
    if origin is dict:
        return st.dictionaries(scalars[str], _values(args[1], scalars), max_size=2)
    if origin in (Union, types.UnionType):
        return st.one_of([_values(arg, scalars) for arg in args])
    raise NotImplementedError(annotation)


def _field_values(info: FieldInfo, scalars: Scalars) -> st.SearchStrategy:
    """YAML values that a field accepts, its minimum included."""
    if get_args(DefinitionVersion)[1] in info.metadata:
        return st.sampled_from(["20261231000000", 20261231000000])
    values = _values(info.annotation, scalars)
    for constraint in info.metadata:
        if isinstance(constraint, Ge):
            values = values.filter(lambda value, least=constraint.ge: value >= least)
    return values


def documents(model: type[BaseModel], scalars: Scalars) -> st.SearchStrategy[dict[str, Any]]:
    required, optional = {}, {}
    for name, info in model.model_fields.items():
        target = required if info.is_required() else optional
        target[info.alias or name] = st.deferred(lambda i=info: _field_values(i, scalars))
    return st.fixed_dictionaries(required, optional=optional)


class InMemoryFiles(PathEntry):
    """Files in memory, read in the order given."""

    def __init__(self, files: Sequence[tuple[str, bytes]]) -> None:
        super().__init__("memory")
        self._files = dict(files)

    def check(self) -> None: ...

    def list_files(self) -> FileListing:
        return FileListing(files=list(self._files), hidden=[])

    def read(self, uri: str, max_bytes: int | None) -> bytes:
        return self._files[uri]
