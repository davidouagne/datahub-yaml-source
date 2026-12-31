"""The parameters that an assertion compares with, from its operator and the value written."""

import datetime
import json
import math
import re
from typing import NamedTuple

from datahub.metadata.schema_classes import AssertionStdParameterClass, AssertionStdParametersClass

from datahub_yaml_source.models import OPERATORS_WITHOUT_VALUE

_INTEGER = re.compile(r"[+-]?[0-9]+")
_DECIMAL = re.compile(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?")


class _Operand(NamedTuple):
    """One value to compare with."""

    text: str
    number: int | float | None  # None for a text.

    @property
    def parameter(self) -> AssertionStdParameterClass:
        of_type = "STRING" if self.number is None else "NUMBER"
        return AssertionStdParameterClass(value=self.text, type=of_type)


def comparison_parameters(
    operator: str, value: object, *, numeric: bool
) -> AssertionStdParametersClass | None:
    """What DataHub expects for `operator`: None if it takes no value, whatever `value` is.

    `numeric` is for a count or a measure: it is only compared with numbers, quoted or not.
    Raises `ValueError`, saying what is wrong with `value`, if it doesn't suit the operator:
    `expected_value` says what does."""
    if operator in OPERATORS_WITHOUT_VALUE:
        return None
    if value is None:
        raise ValueError("is missing")
    if operator == "BETWEEN":
        return _bounds(value, numeric)
    if operator in ("IN", "NOT_IN"):
        operands = [_operand(item, numeric) for item in _items(value)]
        items = [o.text if o.number is None else o.number for o in operands]
        array = json.dumps(items, ensure_ascii=False)
        return AssertionStdParametersClass(
            value=AssertionStdParameterClass(value=array, type="LIST")
        )
    return AssertionStdParametersClass(value=_operand(value, numeric).parameter)


def expected_value(operator: str, *, numeric: bool) -> str:
    """What `operator` takes, to end the message about a value that doesn't suit it."""
    one = "number" if numeric else "number, a text or a date"
    if operator == "BETWEEN":
        return f"a list of two, the minimum then the maximum, each a {one}"
    if operator in ("IN", "NOT_IN"):
        return f"a list of at least one {one}"
    return f"one {one}"


def _items(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError("isn't a list")
    if not value:
        raise ValueError("is an empty list")
    for item in value:
        if item is None:
            raise ValueError("has an empty item")
        if isinstance(item, list | dict):
            raise ValueError(f"has a {_container(item)} in its list")
    return value


def _bounds(value: object, numeric: bool) -> AssertionStdParametersClass:
    items = _items(value)
    if len(items) != 2:  # noqa: PLR2004 -- The minimum and the maximum.
        raise ValueError(f"is a list of {len(items)}")
    least, most = (_operand(item, numeric) for item in items)
    if least.number is not None and most.number is not None and least.number > most.number:
        raise ValueError("has a minimum over its maximum")
    return AssertionStdParametersClass(minValue=least.parameter, maxValue=most.parameter)


def _container(value: list[object] | dict[object, object]) -> str:
    return "list" if isinstance(value, list) else "mapping"


def _operand(value: object, numeric: bool) -> _Operand:
    if isinstance(value, list | dict):
        raise ValueError(f"is a {_container(value)}")
    if isinstance(value, bool):
        hint = "" if numeric else " (quote it, or use the operator IS_TRUE or IS_FALSE)"
        raise ValueError(f"has a boolean{hint}")
    number: int | float | None = None
    if isinstance(value, int | float):
        number = value
    elif numeric:
        number = _number_in(value) if isinstance(value, str) else None
        if number is None:
            raise ValueError("has something else than numbers")
    elif isinstance(value, datetime.date):  # A `datetime` is one too.
        return _Operand(value.isoformat(), None)
    elif not isinstance(value, str):
        raise ValueError("has something else than numbers, texts or dates")
    if isinstance(number, float) and not math.isfinite(number):
        raise ValueError("has a number that isn't finite")
    return _Operand(str(value), number)


def _number_in(text: str) -> int | float | None:
    if _INTEGER.fullmatch(text):
        return int(text)
    return float(text) if _DECIMAL.fullmatch(text) else None
