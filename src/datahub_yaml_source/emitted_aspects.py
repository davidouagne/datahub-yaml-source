"""The aspects a document emits: one that can't be sent must fail its document, not the sink.

The client checks an aspect against its Avro schema when it serializes it, but only says that
it is invalid. Its `validate()` is asked again about each part, to find the fields at fault.
It also lets NaN and infinity through, which JSON has no way to write: DataHub rejects them,
and the other aspects of the same batch with them (#350).
"""

import math
import reprlib
from collections.abc import Iterable, Iterator
from itertools import islice

# Not in our own requirements: `acryl-datahub` pins the version its classes are generated with.
from avro.schema import ArraySchema, EnumSchema, MapSchema, RecordSchema, Schema, UnionSchema
from avrogen.avrojson import get_global_json_converter
from avrogen.dict_wrapper import DictWrapper
from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.api.workunit import MetadataWorkUnit

_MAX_FAULTS = 5
_MAX_BITS_SHOWN = 128


def check_emitted_aspects(workunits: Iterable[MetadataWorkUnit]) -> None:
    """Raise `ValueError` on the first aspect that can't be sent, with its fields at fault if
    it doesn't match the client's Avro schema or has a number that JSON can't write.

    A patch is checked as a change proposal: its operations are no aspect.
    """
    for wu in workunits:
        name = getattr(wu.metadata, "aspectName", None)
        try:
            wu.metadata.to_obj()
        except Exception as e:
            raise ValueError(f"invalid aspect '{name}': {_reason(wu, e)}") from e
        aspect = getattr(wu.metadata, "aspect", None)
        if aspect is not None and (
            faults := _listed(_non_finite_faults(aspect.RECORD_SCHEMA, aspect, ""))
        ):
            raise ValueError(f"invalid aspect '{name}': {faults}")


def _reason(wu: MetadataWorkUnit, error: Exception) -> str:
    metadata = wu.metadata
    checked = metadata.aspect if isinstance(metadata, MetadataChangeProposalWrapper) else metadata
    if checked is None or checked.validate():  # Such as a number too long to write.
        return str(error)
    return _listed(_faults(checked.RECORD_SCHEMA, checked, ""))


def _listed(faults: Iterator[str]) -> str:
    found = list(islice(faults, _MAX_FAULTS + 1))
    return "; ".join([*found[:_MAX_FAULTS], *(["..."] if len(found) > _MAX_FAULTS else [])])


def _faults(schema: Schema, value: object, path: str) -> Iterator[str]:
    """What is wrong in an invalid `value`, as deep as it can be told."""
    is_valid = get_global_json_converter().validate
    in_a_part = False
    for part_schema, part, part_path in _parts(schema, value, path):
        if not is_valid(part_schema, part):
            in_a_part = True
            yield from _faults(part_schema, part, part_path)
    if not in_a_part:
        yield f"{path or 'its value'} is {_shown(value)}, expected {_described(schema)}"


def _non_finite_faults(schema: Schema, value: object, path: str) -> Iterator[str]:
    if isinstance(value, float) and not math.isfinite(value):
        yield f"{path} is {value}, expected a finite number"
    for part in _parts(schema, value, path):
        yield from _non_finite_faults(*part)


def _shown(value: object) -> str:
    # Not left to `reprlib`: depending on the version of Python, it raises over 4300 digits or
    # shows a memory address, which changes at each run.
    if isinstance(value, int) and value.bit_length() > _MAX_BITS_SHOWN:
        return "an int too long to show"
    try:
        return reprlib.repr(value)
    except ValueError:  # Such an integer within a list or a mapping.
        return f"a {type(value).__name__} too long to show"


def _parts(schema: Schema, value: object, path: str) -> Iterator[tuple[Schema, object, str]]:
    """The schema, value and path of each part of `value`; none for a scalar, or for a value
    that isn't of the schema's type at all."""
    if isinstance(schema, UnionSchema):
        for branch in schema.schemas:
            yield from _parts(branch, value, path)
    elif isinstance(schema, RecordSchema) and isinstance(value, DictWrapper):
        if value.RECORD_SCHEMA.fullname == schema.fullname:
            for field in schema.fields:
                part = value.get(field.name)  # type: ignore[no-untyped-call]  # not annotated
                yield field.type, part, f"{path}.{field.name}".lstrip(".")
    elif isinstance(schema, ArraySchema) and isinstance(value, list):
        for i, item in enumerate(value):
            yield schema.items, item, f"{path}[{i}]"
    elif isinstance(schema, MapSchema) and isinstance(value, dict):
        for key, item in value.items():
            yield schema.values, item, f"{path}.{key}"


def _described(schema: Schema) -> str:
    if isinstance(schema, UnionSchema):
        return " or ".join(_described(branch) for branch in schema.schemas)
    if isinstance(schema, EnumSchema):
        return f"one of {', '.join(schema.symbols)}"
    return str(schema.name if isinstance(schema, RecordSchema) else schema.type)
