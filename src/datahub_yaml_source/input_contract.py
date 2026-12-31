"""The Input contract (ADR-0010): which keys of a YAML document the models describe, and
which values YAML must not rewrite."""

import datetime
import functools
from collections.abc import Iterator, Mapping
from typing import Any, NamedTuple, get_args

from pydantic import BaseModel

# The Free-form zones whose values are checked against the text written.
PROPERTY_MAPS = frozenset({"properties", "hyperParameters", "customProperties", "nativeResults"})
STRUCTURED_PROPERTIES = "structuredProperties"

# The Free-form zones: mappings whose keys the user chooses, so none is unknown. A field of
# one of these names that has a model, such as an assertion's `properties`, isn't one.
FREE_FORM_ZONES = PROPERTY_MAPS | {"customHeaders", STRUCTURED_PROPERTIES}


class _Field(NamedTuple):
    keys: tuple[str, ...]  # The YAML keys it is read from: the first one present wins.
    model: type[BaseModel] | None  # Of its value, or of each item of its value.


def unknown_fields(raw: Mapping[Any, Any], model: type[BaseModel]) -> list[str]:
    """The path of each key of `raw` that `model` doesn't describe, at any depth, sorted.

    `raw` must have passed the validation of `model`. Paths follow the YAML as written:
    `schema.fields[0].descripton`.
    """
    return sorted(_unknown_in_mapping(raw, model, ""))


def free_form_zones(
    raw: Mapping[Any, Any], model: type[BaseModel]
) -> Iterator[tuple[str, dict[str, Any]]]:
    """The Free-form zones of `raw`, at any depth, with the key of each. `raw` must have
    passed the validation of `model`."""
    for key, field in _described(raw, model).items():
        value = raw[key]
        if field.model is None:
            if key in FREE_FORM_ZONES and isinstance(value, dict):
                yield key, value
            continue
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, dict):
                yield from free_form_zones(item, field.model)


def is_rewritten(value: object, written: str, emitted: str) -> bool:
    """Whether `emitted`, the text of the scalar `value`, isn't the one written. `true` and
    `false` are accepted in any case, though emitted as `True` and `False`."""
    if isinstance(value, bool) and written.lower() in ("true", "false"):
        return False
    return not isinstance(value, str) and emitted != written


def is_structured_value(value: object) -> bool:
    """Whether a structured property may have `value`, whatever its type. A date without
    quotes is emitted as text."""
    return isinstance(value, str | int | float | datetime.date) and not isinstance(value, bool)


def has_value_type(value: object, value_type: str) -> bool:
    """Whether a structured property of this `valueType` may have `value`. All the types but
    `number` hold text. What the text must be is up to the server."""
    return isinstance(value, int | float) == (value_type == "number")


def _described(raw: Mapping[Any, Any], model: type[BaseModel]) -> dict[str, _Field]:
    """The field that each key of `raw` is read as."""
    described = {}
    for field in _fields(model):
        key = next((key for key in field.keys if key in raw), None)
        if key is not None:
            described[key] = field
    return described


def _unknown_in_mapping(
    raw: Mapping[Any, Any], model: type[BaseModel], prefix: str
) -> Iterator[str]:
    described = _described(raw, model)
    for key, value in raw.items():
        path = f"{prefix}{key}"
        if key not in described:
            yield path
        elif described[key].model is not None or key not in FREE_FORM_ZONES:
            yield from _unknown_in_value(value, described[key].model, path)


def _unknown_in_value(value: object, model: type[BaseModel] | None, path: str) -> Iterator[str]:
    # The models have no list of lists. A single item may stand for a list: it has no index.
    items = (
        [(f"{path}[{i}]", item) for i, item in enumerate(value)]
        if isinstance(value, list)
        else [(path, value)]
    )
    for item_path, item in items:
        if not isinstance(item, dict):
            continue
        if model is None:  # Where any value is accepted, no key is described.
            yield from (f"{item_path}.{key}" for key in item)
        else:
            yield from _unknown_in_mapping(item, model, f"{item_path}.")


@functools.cache
def _fields(model: type[BaseModel]) -> tuple[_Field, ...]:
    by_name = model.model_config.get("populate_by_name", False)
    fields = []
    for name, info in model.model_fields.items():
        if info.alias is None:
            keys: tuple[str, ...] = (name,)
        else:
            keys = (info.alias, name) if by_name else (info.alias,)
        fields.append(_Field(keys, _model_in(info.annotation)))
    return tuple(fields)


def _model_in(annotation: object) -> type[BaseModel] | None:
    """The model in `X`, `X | None`, `list[X]`, `X | list[X]`...: no field has two."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    return next((found for arg in get_args(annotation) if (found := _model_in(arg))), None)
