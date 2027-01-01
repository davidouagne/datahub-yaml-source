"""Which values the definitions of the tree let a structured property have (ADR-0010).

Loading reports the faults found here, and compiling leaves out the aspect that has one: both
must ask the same question, or an aspect would be lost without a word.
"""

import datetime
import math
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from datahub_yaml_source.input_contract import has_value_type, is_structured_value
from datahub_yaml_source.models import StructuredPropertyDoc


def emitted_value(value: object) -> str | float:
    """A value of a structured property as it is emitted: a date without quotes is a text."""
    return value if isinstance(value, int | float) else str(value)


def is_rejected_number(value: object) -> bool:
    return isinstance(value, float) and not math.isfinite(value)


def wrong_allowed_values(doc: StructuredPropertyDoc) -> list[tuple[int, object]]:
    """The `allowedValues` that don't have the type of the property, with their index. A
    definition that has one is refused."""
    return [
        (i, v.value)
        for i, v in enumerate(doc.allowedValues or [])
        if not is_structured_value(v.value)
        or isinstance(v.value, datetime.datetime)
        or not has_value_type(v.value, doc.valueType)
        or is_rejected_number(v.value)
    ]


def values_of(value: Any) -> list[Any]:  # noqa: ANN401 -- as the YAML gives it
    """The values that one property is given: a single one needs no list."""
    return value if isinstance(value, list) else [value]


class PropertyRule:
    """What one definition allows. One object per property: it is compared by identity."""

    def __init__(self, doc: StructuredPropertyDoc) -> None:
        self.value_type = doc.valueType
        self.is_single = doc.cardinality == "SINGLE"
        self.allowed = tuple(emitted_value(v.value) for v in doc.allowedValues or [])
        """As emitted, in the order of the definition. Empty if any value is allowed."""
        self._allowed = frozenset(self.allowed)

    def has_type_of(self, value: object) -> bool:
        return is_structured_value(value) and has_value_type(value, self.value_type)

    def allows(self, value: object) -> bool:
        """Whether a `value` of the right type is one of the allowed ones."""
        return not self._allowed or emitted_value(value) in self._allowed


class FaultKind(Enum):
    TOO_MANY_VALUES = auto()
    WRONG_TYPE = auto()
    NOT_ALLOWED = auto()


@dataclass(frozen=True)
class Fault:
    index: int  # Of the value; of the first one of the property for `TOO_MANY_VALUES`.
    kind: FaultKind
    rule: PropertyRule
    count: int  # How many values the property has.


def find_faults(
    assigned: Sequence[tuple[str, object]], rule_of: Callable[[str], PropertyRule | None]
) -> Iterator[Fault]:
    """What is wrong in the values of one entity or column, given as (name of the property,
    value). `rule_of` gives None for a property whose values aren't to compare. Two names may
    be the same property: its name and its URN."""
    rules = [rule_of(name) for name, _ in assigned]
    counts = Counter(rule for rule in rules if rule is not None)
    counted = set()
    for i, ((_, value), rule) in enumerate(zip(assigned, rules, strict=True)):
        if rule is None:
            continue
        count = counts[rule]
        if rule.is_single and count > 1 and rule not in counted:
            yield Fault(i, FaultKind.TOO_MANY_VALUES, rule, count)
        counted.add(rule)
        if not rule.has_type_of(value):
            yield Fault(i, FaultKind.WRONG_TYPE, rule, count)
        elif not rule.allows(value):
            yield Fault(i, FaultKind.NOT_ALLOWED, rule, count)


def is_left_out(
    properties: Mapping[str, Any], rule_of: Callable[[str], PropertyRule | None]
) -> bool:
    """Whether the `structuredProperties` of an entity or a column aren't emitted: DataHub
    would refuse them, and those of every other entity of the same batch."""
    assigned = [(name, item) for name, value in properties.items() for item in values_of(value)]
    return any(True for _ in find_faults(assigned, rule_of))
