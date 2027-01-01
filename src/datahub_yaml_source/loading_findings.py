"""What loading can find, besides the documents. `YamlSourceReport` says what each one means
to the user.

To add a kind of finding, declare it here, add it to `LoadingFinding`, record it in `loader`
and give it a message in `YamlSourceReport.record_loading_finding`: mypy fails until it has
one.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FileScanned:
    """A file (local path or remote URI) is about to be read."""

    uri: str


@dataclass(frozen=True)
class ParseFailure:
    """A file that can't be read or parsed, or one invalid document in it: skipped."""

    uri: str
    cause: str


@dataclass(frozen=True)
class UnknownFields:
    """Fields that are misspelled or not valid where they are in the document: ignored."""

    uri: str
    document: str  # What the document is: `kind=TAG`, `aspectName=OPERATION`.
    paths: tuple[str, ...]


@dataclass(frozen=True)
class UnusedFields:
    """Fields that the models describe, but that this type of document doesn't use: ignored."""

    uri: str
    document: str  # As in `UnknownFields`.
    unused_by: str  # Its type: `a SQL assertion`.
    paths: tuple[str, ...]


@dataclass(frozen=True)
class AmbiguousValue:
    """A value of a property map, of a structured property or of a frequency that isn't emitted
    as it is written. Lines count from 1."""

    line: int
    key: str  # For a frequency, its path: all of them have the same key.
    written: str | None  # None for a list or a mapping.
    emitted: str


@dataclass(frozen=True)
class NumberInAnotherBase:
    """A number that YAML reads in base 8, 16, 2 or 60, in any other field. Lines count from
    1."""

    line: int
    path: str  # From the top of the document: `assertion.value[1]`.
    written: str
    read: str


@dataclass(frozen=True)
class AmbiguousValues:
    """Ambiguous values of one document: emitted all the same. Those of its property maps and
    frequencies come while it is loaded. Its numbers in another base come apart, once every
    entry is loaded: a structured property may already have a report for its value."""

    uri: str
    document: str  # As in `UnknownFields`.
    values: tuple[AmbiguousValue | NumberInAnotherBase, ...]


@dataclass(frozen=True)
class MistypedValue:
    """A value of a structured property that doesn't match its `valueType`. Lines count from
    1."""

    line: int
    key: str
    written: str | None  # None for a list or a mapping.
    emitted: str
    value_type: str


@dataclass(frozen=True)
class NotAllowedValue:
    """A value of a structured property that isn't in its `allowedValues`. Lines count from
    1."""

    line: int
    key: str
    written: str
    emitted: str
    allowed: tuple[str, ...]  # The first ones, as the message shows them.
    allowed_count: int


@dataclass(frozen=True)
class TooManyValues:
    """Several values for a structured property that has one at most. Lines count from 1."""

    line: int  # Of the first value.
    key: str
    count: int


StructuredValueFinding = AmbiguousValue | MistypedValue | NotAllowedValue | TooManyValues


@dataclass(frozen=True)
class InvalidStructuredValues:
    """The values of one document that its structured properties can't have, and the dates with
    a time that YAML rewrites. Found once every
    entry is loaded, since any file may declare a property."""

    uri: str
    document: str  # As in `UnknownFields`.
    values: tuple[StructuredValueFinding, ...]
    left_out: tuple[str, ...]
    """The path of each `structuredProperties` that isn't emitted: not the ones whose faults are
    all on properties declared nowhere, or only rewritten dates."""


@dataclass(frozen=True)
class DuplicateKey:
    """A key repeated within one YAML mapping: its last value is kept. Lines count from 1."""

    uri: str
    key: str
    line: int
    first_line: int


@dataclass(frozen=True)
class HiddenFilesSkipped:
    """The hidden files that no entry reads, all together, once every entry is loaded."""

    uris: tuple[str, ...]


@dataclass(frozen=True)
class UnusableEntry:
    """A path entry that can't be used, so nothing more is read from it."""

    entry: str
    cause: str


@dataclass(frozen=True)
class EmptyEntry:
    """A usable path entry that holds no file to read, or only hidden ones."""

    entry: str


LoadingFinding = (
    FileScanned
    | ParseFailure
    | UnknownFields
    | UnusedFields
    | AmbiguousValues
    | InvalidStructuredValues
    | DuplicateKey
    | HiddenFilesSkipped
    | UnusableEntry
    | EmptyEntry
)
