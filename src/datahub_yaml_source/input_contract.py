"""The Input contract (ADR-0010): which keys of a YAML document the models describe, which
of them each type and operator of assertion uses, and which values YAML must not rewrite."""

import datetime
import functools
import re
from collections.abc import Iterator, Mapping
from typing import Any, NamedTuple, cast, get_args

from pydantic import BaseModel

from datahub_yaml_source.models import OPERATORS_WITHOUT_VALUE, AssertionAssertionDoc

# The Free-form zones whose values are checked against the text written.
PROPERTY_MAPS = frozenset({"properties", "hyperParameters", "customProperties", "nativeResults"})
STRUCTURED_PROPERTIES = "structuredProperties"

# The Free-form zones: mappings whose keys the user chooses, so none is unknown. A field of
# one of these names that has a model, such as an assertion's `properties`, isn't one.
FREE_FORM_ZONES = PROPERTY_MAPS | {"customHeaders", STRUCTURED_PROPERTIES}

# `fromisoformat` alone accepts other forms, such as `20261224`.
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_FIRST_YEAR = 1000


class _Subtypes(NamedTuple):
    key: str  # The field that has the subtype.
    default: str
    fields: dict[str, frozenset[str]]  # What each subtype uses, besides the fields of its type.


class _Comparison(NamedTuple):
    operator: str  # The field that has the operator.
    default: str
    value: str  # The field that has the value, unused if the operator takes none.


# The fields that each type of assertion uses, besides `type` and `entityUrn`: those that its
# builder emits. `tests/unit/test_unused_assertion_fields.py` compares the two.
_ASSERTION_FIELDS: dict[str, frozenset[str]] = {
    "FRESHNESS": frozenset({"freshnessType", "scheduleType"}),
    "VOLUME": frozenset({"volumeType", "operator", "value"}),
    "SQL": frozenset({"sqlType", "statement", "operator", "value", "changeType"}),
    "FIELD": frozenset({"fieldType", "fieldPath", "dataType", "nativeDataType"}),
    "DATA_SCHEMA": frozenset({"schemaFields", "compatibility"}),
    "CUSTOM": frozenset({"customType", "fieldPath", "logic"}),
}
_ASSERTION_SUBTYPES = {
    "FRESHNESS": _Subtypes(
        "scheduleType",
        "CRON",
        {
            "CRON": frozenset({"cron", "timezone"}),
            "FIXED_INTERVAL": frozenset({"fixedInterval"}),
            "SINCE_THE_LAST_CHECK": frozenset(),
        },
    ),
    "VOLUME": _Subtypes(
        "volumeType",
        "ROW_COUNT_TOTAL",
        {"ROW_COUNT_TOTAL": frozenset(), "ROW_COUNT_CHANGE": frozenset({"changeType"})},
    ),
    "FIELD": _Subtypes(
        "fieldType",
        "FIELD_VALUES",
        {
            "FIELD_VALUES": frozenset({"operator", "value", "excludeNulls"}),
            "FIELD_METRIC": frozenset({"metric", "metricOperator", "metricValue"}),
        },
    ),
}


# By type, or by subtype if the type has some.
_ASSERTION_COMPARISONS = {
    "SQL": _Comparison("operator", "GREATER_THAN", "value"),
    "ROW_COUNT_TOTAL": _Comparison("operator", "GREATER_THAN_OR_EQUAL_TO", "value"),
    "ROW_COUNT_CHANGE": _Comparison("operator", "GREATER_THAN_OR_EQUAL_TO", "value"),
    "FIELD_VALUES": _Comparison("operator", "NOT_NULL", "value"),
    "FIELD_METRIC": _Comparison("metricOperator", "EQUAL_TO", "metricValue"),
}


class _Field(NamedTuple):
    keys: tuple[str, ...]  # The YAML keys it is read from: the first one present wins.
    model: type[BaseModel] | None  # Of its value, or of each item of its value.


def unknown_fields(raw: Mapping[Any, Any], model: type[BaseModel]) -> list[str]:
    """The path of each key of `raw` that `model` doesn't describe, at any depth, sorted.

    `raw` must have passed the validation of `model`. Paths follow the YAML as written:
    `schema.fields[0].descripton`.
    """
    return sorted(_unknown_in_mapping(raw, model, ""))


def unused_assertion_fields(
    raw: Mapping[Any, Any], assertion: AssertionAssertionDoc
) -> tuple[str, list[str]]:
    """What `assertion` is, such as `a FIELD assertion with fieldType FIELD_VALUES`, and the
    path of each key of `raw` that the model describes but that such an assertion doesn't use,
    sorted. The operator is given only if it takes no value and `raw` has one. `raw` is the
    mapping that `assertion` was read from."""
    described = f"a {assertion.type} assertion"
    used = _ASSERTION_FIELDS[assertion.type] | {"type", "entityUrn"}
    shape: str = assertion.type
    joined_by = "with"
    if subtypes := _ASSERTION_SUBTYPES.get(assertion.type):
        shape = getattr(assertion, subtypes.key) or subtypes.default
        described += f" with {subtypes.key} {shape}"
        joined_by = "and"
        used |= subtypes.fields[shape]
    if compared := _ASSERTION_COMPARISONS.get(shape):
        operator = getattr(assertion, compared.operator) or compared.default
        if operator in OPERATORS_WITHOUT_VALUE and compared.value in raw:
            described += f" {joined_by} {compared.operator} {operator}"
            used -= {compared.value}
    unused = (raw.keys() & AssertionAssertionDoc.model_fields.keys()) - used
    return described, sorted(f"assertion.{key}" for key in unused)


def free_form_zones(
    raw: Mapping[Any, Any], model: type[BaseModel], prefix: str = ""
) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """The Free-form zones of `raw`, at any depth, with the key and the path of each. `raw`
    must have passed the validation of `model`."""
    for key, field in _described(raw, model).items():
        value = raw[key]
        if field.model is None:
            if key in FREE_FORM_ZONES and isinstance(value, dict):
                yield key, f"{prefix}{key}", value
            continue
        for path, item in _items(value, f"{prefix}{key}"):
            if isinstance(item, dict):
                yield from free_form_zones(item, field.model, f"{path}.")


def value_frequencies(raw: Mapping[Any, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """The items of `distinctValueFrequencies` of `raw`, a valid `DATASET_PROFILE`, with the
    path of each. Their `value` is emitted as text, as in a property map."""
    for path, profile in _items(raw.get("fieldProfiles") or [], "fieldProfiles"):
        frequencies = cast("dict[str, Any]", profile).get("distinctValueFrequencies") or []
        for item_path, item in _items(frequencies, f"{path}.distinctValueFrequencies"):
            yield item_path, cast("dict[str, Any]", item)


def is_rewritten(value: object, written: str, emitted: str) -> bool:
    """Whether `emitted`, the text of the scalar `value`, isn't the one written. `true` and
    `false` are accepted in any case, though emitted as `True` and `False`."""
    if isinstance(value, bool) and written.lower() in ("true", "false"):
        return False
    return not isinstance(value, str) and emitted != written


def is_in_another_base(written: str, value: float) -> bool:
    """Whether YAML read `written`, without quotes or a tag, as the number `value` in base 8,
    16, 2 or 60. A leading zero counts even if the value is the same, as in `07`."""
    digits = written.lstrip("+-")
    return ":" in digits or (isinstance(value, int) and len(digits) > 1 and digits[0] == "0")


def is_structured_value(value: object) -> bool:
    """Whether a structured property may have `value`, whatever its type. A date without
    quotes is emitted as text."""
    return isinstance(value, str | int | float | datetime.date) and not isinstance(value, bool)


def has_value_type(value: object, value_type: str) -> bool:
    """Whether a structured property of this `valueType` may have `value`. All the types but
    `number` hold text, and the text of a `date` is a day. What a URN must be is up to the
    server."""
    if value_type == "date":
        return isinstance(value, str | datetime.date) and _is_day(str(value))
    return isinstance(value, int | float) == (value_type == "number")


def _is_day(text: str) -> bool:
    """Whether DataHub takes `text` for a date: `YYYY-MM-DD`, from the year 1000. It is the rule
    of every supported server, except that they turn a day such as 02-30 into another one."""
    if not _DAY.fullmatch(text):
        return False
    try:
        return datetime.date.fromisoformat(text).year >= _FIRST_YEAR
    except ValueError:
        return False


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
    for item_path, item in _items(value, path):
        if not isinstance(item, dict):
            continue
        if model is None:  # Where any value is accepted, no key is described.
            yield from (f"{item_path}.{key}" for key in item)
        else:
            yield from _unknown_in_mapping(item, model, f"{item_path}.")


def _items(value: object, path: str) -> list[tuple[str, object]]:
    """The path of each item of `value`. The models have no list of lists. A single item may
    stand for a list: it has no index."""
    if isinstance(value, list):
        return [(f"{path}[{i}]", item) for i, item in enumerate(value)]
    return [(path, value)]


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
