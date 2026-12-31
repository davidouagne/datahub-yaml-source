"""Multi-document YAML parsing of every file of the `path` entries into a ParsedRepository."""

import logging
from collections.abc import Callable, Generator, Iterable, Iterator
from dataclasses import dataclass
from typing import Any, cast

import yaml
from pydantic import BaseModel, ValidationError
from yaml.constructor import ConstructorError

from datahub_yaml_source.input_contract import is_rewritten, property_maps, unknown_fields
from datahub_yaml_source.kinds import ENTITY_KINDS, KIND_BY_MODEL
from datahub_yaml_source.loading_findings import (
    AmbiguousValue,
    AmbiguousValues,
    DuplicateKey,
    EmptyEntry,
    FileScanned,
    HiddenFilesSkipped,
    LoadingFinding,
    ParseFailure,
    UnknownFields,
    UnusableEntry,
)
from datahub_yaml_source.models import RAW_ASPECT_MODELS, ParsedDoc, RawAspectDoc
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.path_entries import (
    FileSizeExceededError,
    PathEntry,
    UnusablePathEntryError,
)

logger = logging.getLogger(__name__)

# Where loading puts what it finds. It may raise, to stop loading.
RecordFinding = Callable[[LoadingFinding], None]

# Tags of the `<<` key, which merges another mapping in, and of the `=` key, which
# PyYAML's safe loader reads as a plain string but can't build on its own.
_MERGE_TAG = "tag:yaml.org,2002:merge"
_VALUE_TAG = "tag:yaml.org,2002:value"

_MESSAGE_PART_LENGTH = 100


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


class _YamlLoader(yaml.SafeLoader):
    """`yaml.SafeLoader` that also records the keys repeated within a mapping and the node
    of each mapping, and says where a value that can't be built is.

    PyYAML keeps the last value of a repeated key and says nothing. What it builds is
    unchanged.
    """

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self.duplicate_keys: list[_DuplicateKey] = []
        # By the id of the dict built, kept along so that the id stays its own.
        self.mapping_nodes: _MappingNodes = {}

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


def _ambiguous_values(
    properties: dict[str, Any], mapping_nodes: _MappingNodes
) -> Iterator[AmbiguousValue]:
    _, mapping = mapping_nodes[id(properties)]
    # Building the mapping put the pairs that `<<` merges in before its own: the last wins.
    nodes = {key.value: node for key, node in mapping.value}
    for key, value in properties.items():
        node = nodes.get(key)
        if node is None:  # A key that isn't plain text, such as `!!binary`.
            continue
        try:
            emitted = str(value)
        except (ValueError, RecursionError):
            # A number too long or a list too deep has no text: its document fails to build.
            continue
        written = node.value if isinstance(node, yaml.ScalarNode) else None
        if written is None or is_rewritten(value, written, emitted):
            yield AmbiguousValue(
                line=node.start_mark.line + 1,
                key=_shortened(key),
                written=None if written is None else _shortened(written),
                emitted=_shortened(emitted),
            )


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


def _parse_uri_documents(
    uri: str, text: str, record: RecordFinding, repository: ParsedRepository
) -> None:
    """Parse one URI's multi-document YAML text and add every document to `repository`.
    Problems are recorded rather than raised."""
    try:
        raw_docs, loader = _load_yaml_documents(text)
    except Exception as e:  # Not only `YAMLError`: too deep a nesting is a `RecursionError`.
        record(ParseFailure(uri, f"Failed to parse YAML: {e}"))
        return

    for duplicate in loader.duplicate_keys:
        record(DuplicateKey(uri, duplicate.key, duplicate.line, duplicate.first_line))

    for raw_doc in raw_docs:
        if raw_doc is None:
            # Empty document between two `---` separators.
            continue
        try:
            parsed = parse_document(raw_doc)
        except (DocumentParseError, ValidationError) as e:
            record(ParseFailure(uri, f"Invalid document: {e}"))
            continue

        discriminator = "aspectName" if isinstance(parsed, RawAspectDoc) else "kind"
        document = f"{discriminator}={raw_doc[discriminator]}"
        if paths := unknown_fields(raw_doc, type(parsed)):
            record(UnknownFields(uri, document, tuple(paths)))
        ambiguous = [
            value
            for properties in property_maps(raw_doc, type(parsed))
            for value in _ambiguous_values(properties, loader.mapping_nodes)
        ]
        if ambiguous:
            record(AmbiguousValues(uri, document, tuple(ambiguous)))

        getattr(repository, KIND_BY_MODEL[type(parsed)].documents).append(parsed)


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
                _parse_uri_documents(uri, text, record, repository)

    for entry in entries:
        try:
            load(entry)
        except UnusablePathEntryError as e:
            record(UnusableEntry(entry.location, str(e)))

    if hidden:
        # Another entry may have read some of them.
        read_identities = {entry.file_identity(uri) for uri, entry in read.items()}
        skipped = [uri for identity, uri in hidden.items() if identity not in read_identities]
        if skipped:
            record(HiddenFilesSkipped(tuple(skipped)))

    return repository
