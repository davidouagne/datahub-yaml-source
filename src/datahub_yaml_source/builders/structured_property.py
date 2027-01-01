import datetime
import math
import reprlib
from collections.abc import Iterable

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    PropertyValueClass,
    StructuredPropertyDefinitionClass,
    StructuredPropertySettingsClass,
)

from datahub_yaml_source.builders.common import mcp_workunit
from datahub_yaml_source.input_contract import has_value_type, is_structured_value
from datahub_yaml_source.models import StructuredPropertyDoc
from datahub_yaml_source.urns import structured_property_urn

_MAX_WRONG_VALUES = 10
_MAX_BITS_SHOWN = 128

# What a message calls a value that is neither text nor a number. The first match counts: a
# date with a time is a date too.
_NAMES: tuple[tuple[type, str], ...] = (
    (bool, "a boolean"),
    (datetime.datetime, "a date with a time"),
    (datetime.date, "a date"),
    (list, "a list"),
    (dict, "a mapping"),
)
_OTHER_NAME = "neither text nor a number"


def _allowed_values(doc: StructuredPropertyDoc) -> list[PropertyValueClass] | None:
    """Raises `ValueError` if one of them doesn't have the type of the property: DataHub would
    accept it, but no entity could use it, and it can't be removed afterwards."""
    values = doc.allowedValues or []
    wrong = [
        (i, v.value)
        for i, v in enumerate(values)
        if not is_structured_value(v.value)
        or isinstance(v.value, datetime.datetime)
        or not has_value_type(v.value, doc.valueType)
        or _is_rejected_number(v.value)
    ]
    if wrong:
        shown = [
            f"allowedValues[{i}].value is {_described(value)}"
            for i, value in wrong[:_MAX_WRONG_VALUES]
        ]
        listed = " and ".join([", ".join(shown[:-1]), shown[-1]] if len(shown) > 1 else shown)
        if len(wrong) > len(shown):
            listed += f" (the first {len(shown)} of {len(wrong)})"
        advice = _advice(doc.valueType, [value for _, value in wrong])
        raise ValueError(f"'{doc.qualifiedName}' is a {doc.valueType}, but {listed}: {advice}")
    return [
        PropertyValueClass(
            value=str(v.value) if isinstance(v.value, datetime.date) else v.value,
            description=v.description,
        )
        for v in values
    ] or None


def _is_rejected_number(value: object) -> bool:
    return isinstance(value, float) and not math.isfinite(value)


def _described(value: object) -> str:
    if value is None:
        return "empty"
    if isinstance(value, str):
        return f"the text {reprlib.repr(value)}"
    if _is_rejected_number(value):
        return f"{value}, which DataHub rejects"
    if isinstance(value, int | float) and not isinstance(value, bool):
        # Python refuses to write over 4300 digits.
        if isinstance(value, int) and value.bit_length() > _MAX_BITS_SHOWN:
            return "a number too long to show"
        return f"the number {value}"
    return next((name for type_, name in _NAMES if isinstance(value, type_)), _OTHER_NAME)


def _advice(value_type: str, wrong: list[object]) -> str:
    several = len(wrong) > 1
    if value_type == "number":
        return f"write {'numbers' if several else 'a number'}, without quotes"
    if all(isinstance(value, int | float | datetime.date) for value in wrong):
        return f"quote {'them' if several else 'it'}"
    return "write text, in quotes"


def build_structured_property(
    doc: StructuredPropertyDoc,
) -> Iterable[MetadataWorkUnit]:
    # The friendly YAML shorthand for typeQualifier is a flat list of allowed
    # entity-type/urn-type values; DataHub's raw aspect expects a map keyed by
    # qualifier name. "allowedTypes" is the only qualifier used for `urn`-typed
    # structured properties today.
    type_qualifier = {"allowedTypes": doc.typeQualifier} if doc.typeQualifier else None

    settings = None
    if doc.settings:
        settings = StructuredPropertySettingsClass(
            isHidden=doc.settings.isHidden,
            showInSearchFilters=doc.settings.showInSearchFilters,
            showInAssetSummary=doc.settings.showInAssetSummary,
            showAsAssetBadge=doc.settings.showAsAssetBadge,
            showInColumnsTable=doc.settings.showInColumnsTable,
        )

    aspect = StructuredPropertyDefinitionClass(
        qualifiedName=doc.qualifiedName,
        displayName=doc.displayName,
        valueType=f"urn:li:dataType:datahub.{doc.valueType}",
        cardinality=doc.cardinality,
        allowedValues=_allowed_values(doc),
        typeQualifier=type_qualifier,
        entityTypes=[f"urn:li:entityType:datahub.{t}" for t in doc.entityTypes],
        description=doc.description,
    )

    yield mcp_workunit(structured_property_urn(doc.qualifiedName), aspect)

    if settings is not None:
        yield mcp_workunit(structured_property_urn(doc.qualifiedName), settings)
