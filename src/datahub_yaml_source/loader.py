"""Multi-document YAML parsing of every file of the `path` entries into a ParsedRepository."""

import base64
import datetime
import logging
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from typing import Any, NamedTuple, assert_never, cast

import yaml
from pydantic import BaseModel
from yaml.constructor import ConstructorError

from datahub_yaml_source.input_contract import (
    PROPERTY_MAPS,
    STRUCTURED_PROPERTIES,
    free_form_zones,
    is_in_another_base,
    is_rewritten,
    is_structured_value,
    unknown_fields,
    unused_assertion_fields,
    value_frequencies,
)
from datahub_yaml_source.kinds import ENTITY_KINDS, KIND_BY_MODEL
from datahub_yaml_source.loading_findings import (
    AmbiguousValue,
    AmbiguousValues,
    DuplicateKey,
    EmptyEntry,
    FileScanned,
    HiddenFilesSkipped,
    InvalidStructuredValues,
    LoadingFinding,
    MistypedValue,
    NotAllowedValue,
    NumberInAnotherBase,
    ParseFailure,
    StructuredValueFinding,
    TooManyValues,
    UnknownFields,
    UnusableEntry,
    UnusedFields,
)
from datahub_yaml_source.models import (
    RAW_ASPECT_MODELS,
    AssertionDoc,
    DatasetProfileDoc,
    ParsedDoc,
    RawAspectDoc,
)
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.path_entries import (
    FileSizeExceededError,
    PathEntry,
    UnusablePathEntryError,
)
from datahub_yaml_source.structured_values import Fault, FaultKind, find_faults
from datahub_yaml_source.urns import ReferenceIndex

logger = logging.getLogger(__name__)

# Where loading puts what it finds. It may raise, to stop loading.
RecordFinding = Callable[[LoadingFinding], None]

# Tags of the `<<` key, which merges another mapping in, and of the `=` key, which
# PyYAML's safe loader reads as a plain string but can't build on its own.
_MERGE_TAG = "tag:yaml.org,2002:merge"
_VALUE_TAG = "tag:yaml.org,2002:value"
_BINARY_TAG = "tag:yaml.org,2002:binary"

_NUMBER_TAGS = frozenset({"tag:yaml.org,2002:int", "tag:yaml.org,2002:float"})

_MESSAGE_PART_LENGTH = 100
_MAX_ALLOWED_VALUES = 10


class DocumentParseError(ValueError):
    """Raised when a YAML document doesn't match any known kind/aspectName shape."""


_MODEL_BY_KIND: dict[str, type[BaseModel]] = {kind.name: kind.model for kind in ENTITY_KINDS}


def parse_document(raw: dict[str, Any]) -> ParsedDoc:
    """Dispatch a raw YAML document dict to the correct Pydantic model."""
    if not isinstance(raw, dict):
        raise DocumentParseError(f"Expected a YAML mapping document, got {type(raw)}")

    kind = raw.get("kind")
    if kind is not None:
        # A list or a mapping can't be looked up: it is unhashable.
        model_cls = _MODEL_BY_KIND.get(kind) if isinstance(kind, str) else None
        if model_cls is None:
            raise DocumentParseError(
                f"Unknown kind '{kind}'. Supported kinds: {sorted(_MODEL_BY_KIND)}"
            )
        # `_MODEL_BY_KIND` maps each kind to its own `EntityDoc` member; that value type
        # can't be expressed as a useful mypy annotation on the dict.
        return cast("ParsedDoc", model_cls.model_validate(raw))

    if "aspectName" in raw:
        name = raw["aspectName"]
        raw_aspect_cls = RAW_ASPECT_MODELS.get(name) if isinstance(name, str) else None
        if raw_aspect_cls is None:
            raise DocumentParseError(
                f"Unsupported raw aspectName '{name}'. Supported: {sorted(RAW_ASPECT_MODELS)}"
            )
        return raw_aspect_cls.model_validate(raw)

    raise DocumentParseError(
        "Document has neither a 'kind' nor an 'aspectName' field; cannot determine its type."
    )


@dataclass(frozen=True)
class _DuplicateKey:
    key: str
    line: int
    first_line: int


_MappingNodes = dict[int, tuple[dict[Any, Any], yaml.MappingNode]]
# By the id of the node, kept along so that the id stays its own: the number read there.
_Numbers = dict[int, tuple[yaml.ScalarNode, int | float]]


class _YamlLoader(yaml.SafeLoader):
    """`yaml.SafeLoader` that also records the keys repeated within a mapping and the node
    of each mapping, and the numbers written in another base than 10, and says where a value
    that can't be built is.

    PyYAML keeps the last value of a repeated key and says nothing. What it builds is
    unchanged.
    """

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self.duplicate_keys: list[_DuplicateKey] = []
        # By the id of the dict built, kept along so that the id stays its own.
        self.mapping_nodes: _MappingNodes = {}
        self.numbers_in_another_base: _Numbers = {}
        self._untagged_numbers: list[yaml.ScalarNode] = []

    def compose_scalar_node(self, anchor: Any) -> yaml.ScalarNode:  # noqa: ANN401 -- as PyYAML
        # Only the event tells a number from one with an explicit tag, such as `!!int 010`.
        event = self.peek_event()  # type: ignore[no-untyped-call]  # missing from the stubs
        node = super().compose_scalar_node(anchor)
        if event.implicit[0] and node.tag in _NUMBER_TAGS:
            self._untagged_numbers.append(node)
        return node

    def construct_yaml_map(self, node: yaml.MappingNode) -> Generator[dict[Any, Any], None, None]:
        """As PyYAML does: a mapping may hold itself, so it is given before it is filled."""
        data: dict[Any, Any] = {}
        yield data
        data.update(self.construct_mapping(node))
        self.mapping_nodes[id(data)] = (data, node)

    def construct_document(self, node: yaml.Node) -> object:
        # Read the keys before construction, which inlines `<<` merges into the
        # mapping: an overridden merged key would then look like a duplicate.
        # Compare them after, so that a key that can't be built raises as usual.
        mappings = list(_mapping_keys(node, set()))
        document = super().construct_document(node)
        for key_nodes in mappings:
            self._record_duplicate_keys(key_nodes)
        for number in self._untagged_numbers:
            value = cast("int | float", self.construct_object(number))
            if is_in_another_base(number.value, value):
                self.numbers_in_another_base[id(number)] = (number, value)
        self._untagged_numbers.clear()
        return document

    def construct_object(self, node: yaml.Node, deep: bool = False) -> object:
        try:
            return super().construct_object(node, deep)
        except yaml.YAMLError:
            raise
        except Exception as e:
            # PyYAML lets the plain Python error of an invalid date, number or boolean
            # through, without a position. A list or a mapping isn't the value to show.
            if not isinstance(node, yaml.ScalarNode):
                raise
            cause = _shortened(f"{type(e).__name__}: {e}")  # It may quote the value.
            raise ConstructorError(
                None, None, f"can't build '{_shortened(node.value)}': {cause}", node.start_mark
            ) from e

    def _record_duplicate_keys(self, key_nodes: list[yaml.ScalarNode]) -> None:
        first_lines: dict[Any, int] = {}
        for node in key_nodes:
            # Compare built keys, as the resulting dict does.
            key = node.value if node.tag == _VALUE_TAG else self.construct_object(node)
            line = node.start_mark.line + 1
            if key in first_lines:
                self.duplicate_keys.append(_DuplicateKey(node.value, line, first_lines[key]))
            else:
                first_lines[key] = line


_YamlLoader.add_constructor("tag:yaml.org,2002:map", _YamlLoader.construct_yaml_map)


def _shortened(text: str) -> str:
    return text if len(text) <= _MESSAGE_PART_LENGTH else f"{text[:_MESSAGE_PART_LENGTH]}..."


def _mapping_keys(node: yaml.Node, visited: set[int]) -> Iterator[list[yaml.ScalarNode]]:
    """The scalar keys of each mapping under `node`, `<<` merges left out."""
    if id(node) in visited:  # An alias shares its anchor's node.
        return
    visited.add(id(node))
    if isinstance(node, yaml.SequenceNode):
        for item in node.value:
            yield from _mapping_keys(item, visited)
    elif isinstance(node, yaml.MappingNode):
        yield [
            key
            for key, _ in node.value
            if isinstance(key, yaml.ScalarNode) and key.tag != _MERGE_TAG
        ]
        for _, value in node.value:
            yield from _mapping_keys(value, visited)


@dataclass(frozen=True)
class _WrittenValue:
    """A value of a Free-form zone or of a frequency, or one item of a list in the first one,
    and how it is written."""

    node: yaml.Node
    path: str
    key: str
    value: object
    written: str | None  # None for a list or a mapping.
    emitted: str | None  # None if it has no text: a number too long, a list too deep.

    def as_ambiguous(self) -> AmbiguousValue:
        return AmbiguousValue(*self._shown())

    def as_mistyped(self, value_type: str) -> MistypedValue:
        return MistypedValue(*self._shown(), value_type)

    def as_not_allowed(self, allowed: Sequence[str | float]) -> NotAllowedValue:
        first = tuple(_literal(value) for value in allowed[:_MAX_ALLOWED_VALUES])
        line, key, written, emitted = self._shown()
        return NotAllowedValue(line, key, written or "", emitted, first, len(allowed))

    def as_too_many(self, count: int) -> TooManyValues:
        line, key, _, _ = self._shown()
        return TooManyValues(line, key, count)

    def _shown(self) -> tuple[int, str, str | None, str]:
        written = None if self.written is None else _shortened(self.written)
        emitted = "..." if self.emitted is None else _shortened(self.emitted)
        return self.node.start_mark.line + 1, _shortened(self.key), written, emitted


def _literal(value: str | float) -> str:
    if isinstance(value, str):
        return f"'{_shortened(value)}'"
    try:
        return _shortened(str(value))
    except ValueError:  # Too long to show.
        return "..."


class _StructuredZone(NamedTuple):
    """The `structuredProperties` of an entity or a column: emitted as a whole, or not."""

    path: str
    values: tuple[_WrittenValue, ...]


@dataclass(frozen=True)
class _DocumentToCheck:
    """What is left to check in a document once every declaration is known."""

    uri: str
    document: str
    root: yaml.MappingNode
    structured: tuple[_StructuredZone, ...]
    """The values that it gives to structured properties."""
    numbers: _Numbers
    """The numbers written in another base, in its whole file."""
    texts: tuple[_WrittenValue, ...]
    """The values of its property maps and frequencies: the numbers there have their own rule."""


def _name(key: yaml.Node) -> str:
    """The name that the models read from a key: they decode a `!!binary` one."""
    if key.tag == _BINARY_TAG:
        return base64.decodebytes(key.value.encode("ascii")).decode()
    return cast("str", key.value)


def _written_values(
    zone: Mapping[Any, Any], path: str, mapping_nodes: _MappingNodes, *, items: bool = False
) -> Iterator[_WrittenValue]:
    """`items`: each item of a list on its own."""
    _, mapping = mapping_nodes[id(zone)]
    # Building the mapping put the pairs that `<<` merges in before its own: the last wins.
    nodes = {_name(key): node for key, node in mapping.value}
    for raw_key, value in zone.items():
        key = raw_key.decode() if isinstance(raw_key, bytes) else raw_key
        node = nodes[key]
        found = [(f"{path}.{key}", value, node)]
        if items and isinstance(value, list):
            found = [
                (f"{path}.{key}[{i}]", item, item_node)
                for i, (item, item_node) in enumerate(zip(value, node.value, strict=True))
            ]
        for item_path, item, item_node in found:
            try:
                emitted = str(item)
            except (ValueError, RecursionError):
                emitted = None
            written = item_node.value if isinstance(item_node, yaml.ScalarNode) else None
            yield _WrittenValue(item_node, item_path, key, item, written, emitted)


def _is_ambiguous(value: _WrittenValue) -> bool:
    if value.emitted is None:  # Its document fails to build, which is reported.
        return False
    return value.written is None or is_rewritten(value.value, value.written, value.emitted)


def _is_rewritten_date(value: _WrittenValue) -> bool:
    """Whether it is a date with a time, without quotes, that isn't emitted as it is written."""
    return isinstance(value.value, datetime.datetime) and _is_ambiguous(value)


def _numbers_in_another_base(
    document: _DocumentToCheck, invalid: Iterable[_WrittenValue]
) -> Iterator[NumberInAnotherBase]:
    """The numbers of `document` in another base, each one once, without those that are emitted
    as text and the `invalid` ones, which have their own report. Not recursive: the nesting may
    be deeper than Python allows."""
    own_report = [*document.texts, *invalid]
    visited = {id(value.node) for value in own_report if value.written is not None}
    # The report of a list or a mapping doesn't name its numbers: if an anchor shares it with
    # another field, they are still to report there. So it is left out of its own place only.
    left_out = {(value.path, id(value.node)) for value in own_report}
    stack: list[tuple[str | None, yaml.Node]] = [(None, document.root)]
    while stack:
        path, node = stack.pop()
        if id(node) in visited:  # An alias shares its anchor's node.
            continue
        visited.add(id(node))
        children: list[tuple[str, yaml.Node]] = []
        if isinstance(node, yaml.SequenceNode):
            children = [(f"{path}[{i}]", item) for i, item in enumerate(node.value)]
        elif isinstance(node, yaml.MappingNode):
            # The last pair of a key wins, and `<<` merges are already in, before the others.
            # In the order of the text, a shared value is found where it is written.
            pairs = {(key.tag, key.value): (key, value) for key, value in _scalar_pairs(node)}
            prefix = "" if path is None else f"{path}."
            children = [
                (f"{prefix}{key.value}", value)
                for key, value in sorted(pairs.values(), key=lambda p: p[0].start_mark.index)
            ]
        elif id(node) in document.numbers:
            _, number = document.numbers[id(node)]
            try:
                read = _shortened(str(number))
            except ValueError:  # Too long to show.
                read = "..."
            # Its anchor may be on a line above.
            line = node.end_mark.line + 1
            yield NumberInAnotherBase(line, path or "", _shortened(node.value), read)
        kept = [(path, child) for path, child in children if (path, id(child)) not in left_out]
        if len(kept) < len(children):
            # Where an alias shares it, they aren't left out. This ends even if it holds itself:
            # its path is longer there.
            visited.remove(id(node))
        stack.extend(reversed(kept))


def _scalar_pairs(node: yaml.MappingNode) -> Iterator[tuple[yaml.ScalarNode, yaml.Node]]:
    return ((key, value) for key, value in node.value if isinstance(key, yaml.ScalarNode))


def _check_once_all_loaded(
    documents: Iterable[_DocumentToCheck], repository: ParsedRepository, record: RecordFinding
) -> None:
    index = ReferenceIndex(repository)
    for document in documents:
        found: list[StructuredValueFinding] = []
        invalid: list[_WrittenValue] = []  # The report of several values names none of them.
        left_out = []
        for zone in document.structured:
            assigned = [(value.key, value.value) for value in zone.values]
            faults = list(find_faults(assigned, index.structured_property_rule))
            if faults:
                left_out.append(zone.path)
            by_index = {i: list(group) for i, group in groupby(faults, key=lambda f: f.index)}
            for i, value in enumerate(zone.values):
                of_value = by_index.get(i, [])
                found += [_finding_of(value, fault) for fault in of_value]
                if any(fault.kind is not FaultKind.TOO_MANY_VALUES for fault in of_value):
                    invalid.append(value)
                elif not is_structured_value(value.value):  # Not declared, but never valid.
                    found.append(value.as_ambiguous())
                    invalid.append(value)
                elif _is_rewritten_date(value):  # Valid, so still emitted.
                    found.append(value.as_ambiguous())
        if found:
            record(
                InvalidStructuredValues(
                    document.uri, document.document, tuple(found), tuple(left_out)
                )
            )
        if document.numbers and (numbers := tuple(_numbers_in_another_base(document, invalid))):
            record(AmbiguousValues(document.uri, document.document, numbers))


def _finding_of(value: _WrittenValue, fault: Fault) -> StructuredValueFinding:
    match fault.kind:
        case FaultKind.TOO_MANY_VALUES:
            return value.as_too_many(fault.count)
        case FaultKind.NOT_ALLOWED:
            return value.as_not_allowed(fault.rule.allowed)
        case FaultKind.WRONG_TYPE:
            # Not to be quoted for a number or a date: it would only become another text.
            if fault.rule.value_type in ("number", "date") or is_structured_value(value.value):
                return value.as_mistyped(fault.rule.value_type)
            return value.as_ambiguous()
        case _:
            assert_never(fault.kind)


def _load_yaml_documents(text: str) -> tuple[list[Any], _YamlLoader]:
    """`yaml.safe_load_all`, plus the loader, for what it recorded on the way."""
    loader = _YamlLoader(text)
    try:
        raw_docs = []
        while loader.check_data():  # type: ignore[no-untyped-call]  # missing from the stubs
            raw_docs.append(loader.get_data())
        return raw_docs, loader
    finally:
        loader.dispose()


def _check_fields(
    raw_doc: dict[str, Any], parsed: ParsedDoc, uri: str, document: str, record: RecordFinding
) -> None:
    """Record the fields of one document that nothing reads."""
    if paths := unknown_fields(raw_doc, type(parsed)):
        record(UnknownFields(uri, document, tuple(paths)))
    if isinstance(parsed, AssertionDoc):
        unused_by, paths = unused_assertion_fields(raw_doc["assertion"], parsed.assertion)
        if paths:
            record(UnusedFields(uri, document, unused_by, tuple(paths)))


class _ValuesToCheck(NamedTuple):
    texts: tuple[_WrittenValue, ...]
    """Emitted as text: those of the property maps and of the frequencies."""
    structured: tuple[_StructuredZone, ...]
    """Given to structured properties."""


def _values_to_check(
    raw_doc: dict[str, Any], parsed: ParsedDoc, mapping_nodes: _MappingNodes
) -> _ValuesToCheck:
    texts: list[_WrittenValue] = []
    structured: list[_StructuredZone] = []
    for key, path, zone in free_form_zones(raw_doc, type(parsed)):
        if key in PROPERTY_MAPS:
            texts += _written_values(zone, path, mapping_nodes)
        elif key == STRUCTURED_PROPERTIES:
            values = _written_values(zone, path, mapping_nodes, items=True)
            structured.append(_StructuredZone(path, tuple(values)))
    if isinstance(parsed, DatasetProfileDoc):
        for path, item in value_frequencies(raw_doc):
            values = _written_values(item, path, mapping_nodes)
            # Shown by their path: all of them have the same key.
            texts += [replace(v, key=v.path) for v in values if v.key == "value"]
    return _ValuesToCheck(tuple(texts), tuple(structured))


def _parse_uri_documents(
    uri: str, text: str, record: RecordFinding, repository: ParsedRepository
) -> list[_DocumentToCheck]:
    """Parse one URI's multi-document YAML text and add every document to `repository`.
    Problems are recorded rather than raised. Returns what is left to check once every
    declaration is known."""
    try:
        raw_docs, loader = _load_yaml_documents(text)
    except Exception as e:  # Not only `YAMLError`: too deep a nesting is a `RecursionError`.
        record(ParseFailure(uri, f"Failed to parse YAML: {e}"))
        return []

    for duplicate in loader.duplicate_keys:
        record(DuplicateKey(uri, duplicate.key, duplicate.line, duplicate.first_line))

    to_check = []
    for raw_doc in raw_docs:
        if raw_doc is None:
            # Empty document between two `---` separators.
            continue
        try:
            parsed = parse_document(raw_doc)
        except ValueError as e:  # A pydantic error is one, and so is a number too long to show.
            record(ParseFailure(uri, f"Invalid document: {e}"))
            continue

        discriminator = "aspectName" if isinstance(parsed, RawAspectDoc) else "kind"
        document = f"{discriminator}={raw_doc[discriminator]}"
        _check_fields(raw_doc, parsed, uri, document, record)
        texts, structured = _values_to_check(raw_doc, parsed, loader.mapping_nodes)
        ambiguous = tuple(value for value in texts if _is_ambiguous(value))
        if ambiguous:
            record(AmbiguousValues(uri, document, tuple(v.as_ambiguous() for v in ambiguous)))
        if structured or loader.numbers_in_another_base:
            to_check.append(
                _DocumentToCheck(
                    uri,
                    document,
                    root=loader.mapping_nodes[id(raw_doc)][1],
                    structured=structured,
                    numbers=loader.numbers_in_another_base,
                    texts=texts,
                )
            )

        getattr(repository, KIND_BY_MODEL[type(parsed)].documents).append(parsed)
    return to_check


def _read_text(
    entry: PathEntry, uri: str, record: RecordFinding, max_input_file_bytes: int | None
) -> str | None:
    """Read and UTF-8-decode one file of `entry`. Returns None, once recorded, if this file
    can't be read or is over the size cap. Raises `UnusablePathEntryError` if the whole
    entry turns out to be unusable."""
    try:
        return entry.read(uri, max_input_file_bytes).decode("utf-8")
    except UnusablePathEntryError:
        raise
    except FileSizeExceededError as e:
        record(ParseFailure(uri, str(e)))
    except Exception as e:
        record(ParseFailure(uri, f"Failed to read file: {e}"))
    return None


def load_repository(
    entries: Iterable[PathEntry],
    record: RecordFinding,
    max_input_file_bytes: int | None = None,
) -> ParsedRepository:
    """Parse every document in every file of `entries` into a ParsedRepository.

    Everything else it finds goes to `record`, as it is found: see `loading_findings`. None
    of it aborts the scan, unless `record` raises. A file reached through several entries is
    read once. How to reach a file (credentials, checkout directory) belongs to its entry.
    """
    repository = ParsedRepository()
    read: dict[str, PathEntry] = {}
    to_check: list[_DocumentToCheck] = []
    hidden: dict[str, str] = {}  # By file identity: entries may skip the same file.

    def load(entry: PathEntry) -> None:
        listing = entry.list_files()
        hidden.update({entry.file_identity(uri): uri for uri in listing.hidden})
        if not listing.files:
            record(EmptyEntry(entry.location))
        for uri in listing.files:
            if uri in read:
                continue
            read[uri] = entry
            record(FileScanned(uri))
            text = _read_text(entry, uri, record, max_input_file_bytes)
            if text is not None:
                to_check.extend(_parse_uri_documents(uri, text, record, repository))

    for entry in entries:
        try:
            load(entry)
        except UnusablePathEntryError as e:
            record(UnusableEntry(entry.location, str(e)))

    _check_once_all_loaded(to_check, repository, record)

    if hidden:
        # Another entry may have read some of them.
        read_identities = {entry.file_identity(uri) for uri, entry in read.items()}
        skipped = [uri for identity, uri in hidden.items() if identity not in read_identities]
        if skipped:
            record(HiddenFilesSkipped(tuple(skipped)))

    return repository
