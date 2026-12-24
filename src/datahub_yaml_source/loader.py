"""File discovery (local directory / S3 prefix / HTTP(S) URL) + multi-document
YAML parsing into a ParsedRepository.

Deliberately does NOT import `datahub.ingestion.source.common.object_store_files`
or `datahub.ingestion.source.aws.aws_common`: both hard-import `boto3` at module
level (DataHub core has no lazy variant), which would force every user of this
source -- including local-only and git-only recipes -- to install the 's3'
extra. Instead, S3 support here only touches boto3 inside the two functions
that need it (`_discover_s3_files` / `_read_s3_bytes`), taking an already
-constructed `AwsConnectionConfig` as a plain argument; the lazy import of that
type itself lives in `yaml_source.py`, where the config is actually built.
HTTP(S) reads are hand-rolled with `requests` (a base acryl-datahub dependency,
so no extra needed) rather than reused from `object_store_files`, for the same
reason.
"""

import logging
import os
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import requests
import yaml
from datahub.ingestion.source.aws.s3_util import is_s3_uri
from datahub.ingestion.source.common.http_connection_config import HTTPConnectionConfig
from pydantic import ValidationError

if TYPE_CHECKING:
    # Only imported for type-checking: eagerly importing this at runtime
    # would hard-import boto3 (see module docstring), forcing it on every
    # user of this source.
    from datahub.ingestion.source.aws.aws_common import AwsConnectionConfig

from datahub_yaml_source.models import (
    AgentSkillDoc,
    AIAgentDoc,
    ApiDoc,
    ApplicationDoc,
    AssertionDoc,
    ChartDoc,
    ContainerDoc,
    DashboardDoc,
    DataFlowDoc,
    DataJobDoc,
    DataPlatformDoc,
    DataProcessInstanceDoc,
    DataProductDoc,
    DatasetDoc,
    DocumentDoc,
    DocumentParseError,
    DomainDoc,
    GlossaryNodeDoc,
    GlossaryTermDoc,
    IncidentDoc,
    MetricDoc,
    MLFeatureDoc,
    MLFeatureTableDoc,
    MLModelDoc,
    MLModelGroupDoc,
    MLPrimaryKeyDoc,
    QueryDoc,
    RawAspectDoc,
    RepositoryDoc,
    SemanticModelDoc,
    ServiceDoc,
    StructuredPropertyDoc,
    TagDoc,
    parse_document,
)

logger = logging.getLogger(__name__)

# Callback invoked for every document that fails to parse, and for every file
# that can't be read: (file_or_uri, message) -> None
OnErrorCallback = Callable[[str, str], None]

# Callback invoked for every entry of `roots` that can't be used at all: (root, cause) -> None
OnUnusableEntryCallback = Callable[[str, str], None]

# Callback invoked once for every discovered file (local path or remote URI),
# before it's read.
OnFileScannedCallback = Callable[[str], None]

# Callback invoked for every entity document with a field that's either
# misspelled or not valid for its `kind`: (file_path, kind, field_names) -> None.
# Not used for RawAspectDoc, whose extra fields *are* the intended payload.
OnUnknownFieldsCallback = Callable[[str, str, list[str]], None]

# Callback invoked for every key repeated within one YAML mapping:
# (file_path, key, line, line_of_first_occurrence) -> None. Lines count from 1.
OnDuplicateKeyCallback = Callable[[str, str, int, int], None]

# Callback invoked with the hidden files left out of a scan: (files_or_uris) -> None.
OnHiddenFilesSkippedCallback = Callable[[list[str]], None]

# Tags of the `<<` key, which merges another mapping in, and of the `=` key, which
# PyYAML's safe loader reads as a plain string but can't build on its own.
_MERGE_TAG = "tag:yaml.org,2002:merge"
_VALUE_TAG = "tag:yaml.org,2002:value"

_HTTP_URI_PATTERN = re.compile(r"^https?://", re.IGNORECASE)
_GLOB_CHARACTERS = frozenset("*?[]")
_HTTP_TIMEOUT_SECONDS = 30
_HTTP_CHUNK_BYTES = 1024 * 1024


def is_http_uri(uri: str) -> bool:
    return bool(_HTTP_URI_PATTERN.match(uri))


def has_glob_characters(value: str) -> bool:
    return any(c in value for c in _GLOB_CHARACTERS)


class FileSizeExceededError(ValueError):
    """A file exceeded the configured `max_input_file_bytes` cap."""


class UnusablePathEntryError(ValueError):
    """An entry of 'path' is missing, isn't a directory, or can't be listed or fetched.
    The message is the cause, without the entry."""


@dataclass
class ParsedRepository:
    platforms: list[DataPlatformDoc] = field(default_factory=list)
    tags: list[TagDoc] = field(default_factory=list)
    glossary_nodes: list[GlossaryNodeDoc] = field(default_factory=list)
    glossary_terms: list[GlossaryTermDoc] = field(default_factory=list)
    structured_properties: list[StructuredPropertyDoc] = field(default_factory=list)
    domains: list[DomainDoc] = field(default_factory=list)
    applications: list[ApplicationDoc] = field(default_factory=list)
    containers: list[ContainerDoc] = field(default_factory=list)
    datasets: list[DatasetDoc] = field(default_factory=list)
    charts: list[ChartDoc] = field(default_factory=list)
    dashboards: list[DashboardDoc] = field(default_factory=list)
    queries: list[QueryDoc] = field(default_factory=list)
    incidents: list[IncidentDoc] = field(default_factory=list)
    documents: list[DocumentDoc] = field(default_factory=list)
    ml_feature_tables: list[MLFeatureTableDoc] = field(default_factory=list)
    ml_features: list[MLFeatureDoc] = field(default_factory=list)
    ml_primary_keys: list[MLPrimaryKeyDoc] = field(default_factory=list)
    ml_model_groups: list[MLModelGroupDoc] = field(default_factory=list)
    ml_models: list[MLModelDoc] = field(default_factory=list)
    semantic_models: list[SemanticModelDoc] = field(default_factory=list)
    metrics: list[MetricDoc] = field(default_factory=list)
    repositories: list[RepositoryDoc] = field(default_factory=list)
    apis: list[ApiDoc] = field(default_factory=list)
    agent_skills: list[AgentSkillDoc] = field(default_factory=list)
    ai_agents: list[AIAgentDoc] = field(default_factory=list)
    services: list[ServiceDoc] = field(default_factory=list)
    data_products: list[DataProductDoc] = field(default_factory=list)
    data_flows: list[DataFlowDoc] = field(default_factory=list)
    data_jobs: list[DataJobDoc] = field(default_factory=list)
    data_process_instances: list[DataProcessInstanceDoc] = field(default_factory=list)
    assertions: list[AssertionDoc] = field(default_factory=list)
    raw_aspects: list[RawAspectDoc] = field(default_factory=list)

    def all_documents(self) -> Iterator[object]:
        """Every document of the repository, kind by kind (raw aspects included)."""
        for kind in fields(self):
            yield from getattr(self, kind.name)

    def _add_catalog_doc(self, doc: object) -> bool:
        """Platform/glossary/governance kinds. Returns whether `doc` matched."""
        if isinstance(doc, DataPlatformDoc):
            self.platforms.append(doc)
        elif isinstance(doc, TagDoc):
            self.tags.append(doc)
        elif isinstance(doc, GlossaryNodeDoc):
            self.glossary_nodes.append(doc)
        elif isinstance(doc, GlossaryTermDoc):
            self.glossary_terms.append(doc)
        elif isinstance(doc, StructuredPropertyDoc):
            self.structured_properties.append(doc)
        elif isinstance(doc, DomainDoc):
            self.domains.append(doc)
        elif isinstance(doc, ApplicationDoc):
            self.applications.append(doc)
        else:
            return False
        return True

    def _add_data_asset_doc(self, doc: object) -> bool:
        """Container/dataset/BI/document kinds. Returns whether `doc` matched."""
        if isinstance(doc, ContainerDoc):
            self.containers.append(doc)
        elif isinstance(doc, DatasetDoc):
            self.datasets.append(doc)
        elif isinstance(doc, ChartDoc):
            self.charts.append(doc)
        elif isinstance(doc, DashboardDoc):
            self.dashboards.append(doc)
        elif isinstance(doc, QueryDoc):
            self.queries.append(doc)
        elif isinstance(doc, IncidentDoc):
            self.incidents.append(doc)
        elif isinstance(doc, DocumentDoc):
            self.documents.append(doc)
        else:
            return False
        return True

    def _add_ml_doc(self, doc: object) -> bool:
        """ML/semantic-layer kinds. Returns whether `doc` matched."""
        if isinstance(doc, MLFeatureTableDoc):
            self.ml_feature_tables.append(doc)
        elif isinstance(doc, MLFeatureDoc):
            self.ml_features.append(doc)
        elif isinstance(doc, MLPrimaryKeyDoc):
            self.ml_primary_keys.append(doc)
        elif isinstance(doc, MLModelGroupDoc):
            self.ml_model_groups.append(doc)
        elif isinstance(doc, MLModelDoc):
            self.ml_models.append(doc)
        elif isinstance(doc, SemanticModelDoc):
            self.semantic_models.append(doc)
        elif isinstance(doc, MetricDoc):
            self.metrics.append(doc)
        else:
            return False
        return True

    def _add_software_ops_doc(self, doc: object) -> bool:
        """Software-catalog/AI-agent/pipeline-ops kinds. Returns whether `doc` matched."""
        if isinstance(doc, RepositoryDoc):
            self.repositories.append(doc)
        elif isinstance(doc, ApiDoc):
            self.apis.append(doc)
        elif isinstance(doc, AgentSkillDoc):
            self.agent_skills.append(doc)
        elif isinstance(doc, AIAgentDoc):
            self.ai_agents.append(doc)
        elif isinstance(doc, ServiceDoc):
            self.services.append(doc)
        elif isinstance(doc, DataProductDoc):
            self.data_products.append(doc)
        elif isinstance(doc, DataFlowDoc):
            self.data_flows.append(doc)
        elif isinstance(doc, DataJobDoc):
            self.data_jobs.append(doc)
        elif isinstance(doc, DataProcessInstanceDoc):
            self.data_process_instances.append(doc)
        elif isinstance(doc, AssertionDoc):
            self.assertions.append(doc)
        elif isinstance(doc, RawAspectDoc):
            self.raw_aspects.append(doc)
        else:
            return False
        return True

    def add(self, doc: object) -> None:
        for dispatch in (
            self._add_catalog_doc,
            self._add_data_asset_doc,
            self._add_ml_doc,
            self._add_software_ops_doc,
        ):
            if dispatch(doc):
                return
        raise TypeError(f"Unrecognized parsed document type: {type(doc)}")  # pragma: no cover


def _is_hidden(segments: Iterable[str]) -> bool:
    """Whether a path below a scanned root has a hidden file or directory in it, such
    as `.github/`: tooling configuration, not metadata."""
    return any(segment.startswith(".") for segment in segments)


def _discover_s3_files(
    prefix: str, aws_connection: "AwsConnectionConfig | None"
) -> tuple[list[str], list[str]]:
    """List every '*.yml' / '*.yaml' object under an s3:// prefix: the ones to read,
    then the hidden ones.

    Lists by prefix (paginated `list_objects_v2`) rather than using DataHub's
    `expand_object_store_glob()` helper: that helper only matches a fixed
    number of '/'-separated segments, so a '**' pattern can't traverse an
    arbitrarily deep layered directory tree (setup/, raw-layer/, ...) the way
    a prefix listing -- or `Path.rglob` for the local case -- can.
    """
    if aws_connection is None:
        raise UnusablePathEntryError("'aws_connection' is required to read an S3 path")

    parsed = urlparse(prefix)
    bucket = parsed.netloc
    key_prefix = parsed.path.lstrip("/")

    keys: list[str] = []
    try:
        paginator = aws_connection.get_s3_client().get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=key_prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if key.lower().endswith((".yml", ".yaml")):
                    keys.append(key)
    except Exception as e:
        raise UnusablePathEntryError(f"could not be listed: {e}") from e

    # A prefix may end within a segment ("meta" for "meta/a.yml"). The user chose that
    # segment, hidden or not, so only the ones that start after the prefix are tested.
    partial = 1 if key_prefix and not key_prefix.endswith("/") else 0
    hidden = {key for key in keys if _is_hidden(key[len(key_prefix) :].split("/")[partial:])}
    return (
        sorted(f"s3://{bucket}/{key}" for key in keys if key not in hidden),
        sorted(f"s3://{bucket}/{key}" for key in hidden),
    )


def _read_s3_bytes(
    uri: str, aws_connection: "AwsConnectionConfig | None", max_bytes: int | None
) -> bytes:
    if aws_connection is None:
        raise ValueError(f"'aws_connection' is required to read S3 path: {uri}")

    parsed = urlparse(uri)
    response = aws_connection.get_s3_client().get_object(
        Bucket=parsed.netloc, Key=parsed.path.lstrip("/")
    )
    body = response["Body"]
    declared_size = response.get("ContentLength")
    if declared_size is not None and max_bytes is not None and declared_size > max_bytes:
        raise FileSizeExceededError(
            f"{uri} is {declared_size} bytes, over the configured "
            f"max_input_file_bytes limit of {max_bytes}"
        )
    if max_bytes is None:
        content: bytes = body.read()
        return content
    # Read at most max_bytes+1 so an oversized object trips the cap without
    # pulling the whole body into memory (a lying/absent ContentLength above).
    data: bytes = body.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise FileSizeExceededError(
            f"{uri} exceeds the configured max_input_file_bytes limit of {max_bytes}"
        )
    return data


def _read_http_bytes(
    uri: str, http_connection: HTTPConnectionConfig | None, max_bytes: int | None
) -> bytes:
    """The body behind `uri`. The file is the whole entry, so failing to fetch it makes
    the entry unusable; a file over `max_bytes` is only a file that can't be read."""
    try:
        return _fetch_http_bytes(uri, http_connection, max_bytes)
    except FileSizeExceededError:
        raise
    except Exception as e:
        raise UnusablePathEntryError(f"could not be fetched: {e}") from e


def _fetch_http_bytes(
    uri: str, http_connection: HTTPConnectionConfig | None, max_bytes: int | None
) -> bytes:
    kwargs = http_connection.to_request_kwargs() if http_connection else {}
    with requests.get(uri, timeout=_HTTP_TIMEOUT_SECONDS, stream=True, **kwargs) as resp:
        resp.raise_for_status()
        declared = resp.headers.get("Content-Length")
        if (
            declared is not None
            and declared.isdigit()
            and max_bytes is not None
            and int(declared) > max_bytes
        ):
            raise FileSizeExceededError(
                f"{uri} is {declared} bytes, over the configured "
                f"max_input_file_bytes limit of {max_bytes}"
            )
        buffer = bytearray()
        for chunk in resp.iter_content(chunk_size=_HTTP_CHUNK_BYTES):
            buffer.extend(chunk)
            if max_bytes is not None and len(buffer) > max_bytes:
                raise FileSizeExceededError(
                    f"{uri} exceeds the configured max_input_file_bytes limit of {max_bytes}"
                )
        return bytes(buffer)


def check_local_directory(path: Path) -> None:
    """Raise `UnusablePathEntryError` unless `path` is a directory that can be listed."""
    try:
        if not path.exists():
            raise UnusablePathEntryError("does not exist")
        if not path.is_dir():
            raise UnusablePathEntryError("is not a directory")
        # `Path.rglob` finds nothing in a directory it can't list, and says nothing.
        with os.scandir(path):
            pass
    except OSError as e:
        raise UnusablePathEntryError(f"could not be listed: {e}") from e


def discover_yaml_files(
    root: str | Path,
    aws_connection: "AwsConnectionConfig | None" = None,
    on_hidden_files_skipped: OnHiddenFilesSkippedCallback | None = None,
) -> list[str]:
    """Resolve one configured 'path' entry into the file URIs to read from it.

    Hidden files, and files in a hidden directory below `root`, are left out and passed
    to `on_hidden_files_skipped`. `root` itself is never tested: naming a hidden
    directory is how to have it read.

    - A local directory is scanned recursively for '*.yml' / '*.yaml' files.
    - An 's3://' entry is treated as a prefix and listed recursively the same
      way (requires `aws_connection`).
    - An 'http(s)://' entry has no notion of a directory listing (there's no
      `list_objects` equivalent for a bare URL), so it is returned as-is -- it
      must be the URL of a single YAML file. Since the format is
      multi-document YAML, one URL can still carry a whole catalog. A glob
      pattern in an http(s) URL is rejected with a clear error rather than
      silently matching nothing.

    Raises `UnusablePathEntryError` when `root` can't be listed.
    """
    root = os.fspath(root)

    if is_http_uri(root):
        if has_glob_characters(root):
            raise UnusablePathEntryError(
                "Glob patterns are not supported for http(s):// URIs. "
                "Provide the URL of a single YAML file instead."
            )
        return [root]

    if is_s3_uri(root):
        files, hidden = _discover_s3_files(root, aws_connection)
    else:
        check_local_directory(Path(root))
        paths = {*Path(root).rglob("*.yml"), *Path(root).rglob("*.yaml")}
        hidden_paths = {p for p in paths if _is_hidden(p.relative_to(root).parts)}
        files = sorted(str(p) for p in paths - hidden_paths)
        hidden = sorted(str(p) for p in hidden_paths)

    if hidden and on_hidden_files_skipped is not None:
        on_hidden_files_skipped(hidden)
    return files


def _file_identity(uri: str) -> str:
    """The same string for one file, however the `path` entry leading to it is written."""
    if is_http_uri(uri) or is_s3_uri(uri):
        return uri
    return os.path.normcase(os.path.realpath(uri))


def _read_uri_text(
    uri: str,
    on_error: OnErrorCallback,
    aws_connection: "AwsConnectionConfig | None",
    http_connection: HTTPConnectionConfig | None,
    max_input_file_bytes: int | None,
) -> str | None:
    """Read and UTF-8-decode one discovered URI. Returns None (after
    reporting via `on_error`) on any read or size-cap failure. Raises
    `UnusablePathEntryError` for a URL that can't be fetched."""
    try:
        if is_http_uri(uri):
            return _read_http_bytes(uri, http_connection, max_input_file_bytes).decode("utf-8")
        if is_s3_uri(uri):
            return _read_s3_bytes(uri, aws_connection, max_input_file_bytes).decode("utf-8")
        file_path = Path(uri)
        if max_input_file_bytes is not None:
            size = file_path.stat().st_size
            if size > max_input_file_bytes:
                raise FileSizeExceededError(
                    f"{uri} is {size} bytes, over the configured "
                    f"max_input_file_bytes limit of {max_input_file_bytes}"
                )
        return file_path.read_text(encoding="utf-8")
    except FileSizeExceededError as e:
        on_error(uri, str(e))
        return None
    except UnusablePathEntryError:
        raise
    except Exception as e:
        on_error(uri, f"Failed to read file: {e}")
        return None


@dataclass(frozen=True)
class _DuplicateKey:
    key: str
    line: int
    first_line: int


class _DuplicateKeyLoader(yaml.SafeLoader):
    """`yaml.SafeLoader` that also records the keys repeated within a mapping.

    PyYAML keeps the last value and says nothing. What it builds is unchanged.
    """

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self.duplicate_keys: list[_DuplicateKey] = []

    def construct_document(self, node: yaml.Node) -> object:
        # Read the keys before construction, which inlines `<<` merges into the
        # mapping: an overridden merged key would then look like a duplicate.
        # Compare them after, so that a key that can't be built raises as usual.
        mappings = list(_mapping_keys(node, set()))
        document = super().construct_document(node)
        for key_nodes in mappings:
            self._record_duplicate_keys(key_nodes)
        return document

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


def _load_yaml_documents(text: str) -> tuple[list[Any], list[_DuplicateKey]]:
    """`yaml.safe_load_all`, plus the duplicate keys found on the way."""
    loader = _DuplicateKeyLoader(text)
    try:
        raw_docs = []
        while loader.check_data():  # type: ignore[no-untyped-call]  # missing from the stubs
            raw_docs.append(loader.get_data())
        return raw_docs, loader.duplicate_keys
    finally:
        loader.dispose()


def _parse_uri_documents(  # noqa: PLR0913, PLR0917  # passes on load_repository's callbacks
    uri: str,
    text: str,
    on_error: OnErrorCallback,
    on_unknown_fields: OnUnknownFieldsCallback | None,
    on_duplicate_key: OnDuplicateKeyCallback | None,
    repository: ParsedRepository,
) -> None:
    """Parse one URI's multi-document YAML text and add every document to
    `repository`, reporting per-document/per-file problems via `on_error`/
    `on_unknown_fields`/`on_duplicate_key` rather than raising."""
    try:
        raw_docs, duplicate_keys = _load_yaml_documents(text)
    except yaml.YAMLError as e:
        on_error(uri, f"Failed to parse YAML: {e}")
        return

    if on_duplicate_key is not None:
        for duplicate in duplicate_keys:
            on_duplicate_key(uri, duplicate.key, duplicate.line, duplicate.first_line)

    for raw_doc in raw_docs:
        if raw_doc is None:
            # Empty document between two `---` separators.
            continue
        try:
            parsed = parse_document(raw_doc)
        except (DocumentParseError, ValidationError) as e:
            on_error(uri, f"Invalid document: {e}")
            continue

        if (
            on_unknown_fields is not None
            and not isinstance(parsed, RawAspectDoc)
            and parsed.model_extra
        ):
            on_unknown_fields(uri, raw_doc.get("kind", "?"), sorted(parsed.model_extra))

        repository.add(parsed)


def load_repository(  # noqa: PLR0913, PLR0917
    roots: str | Path | Sequence[str | Path],
    on_error: OnErrorCallback,
    on_file_scanned: OnFileScannedCallback | None = None,
    on_unknown_fields: OnUnknownFieldsCallback | None = None,
    aws_connection: "AwsConnectionConfig | None" = None,
    http_connection: HTTPConnectionConfig | None = None,
    max_input_file_bytes: int | None = None,
    on_duplicate_key: OnDuplicateKeyCallback | None = None,
    on_hidden_files_skipped: OnHiddenFilesSkippedCallback | None = None,
    on_unusable_entry: OnUnusableEntryCallback | None = None,
) -> ParsedRepository:
    """Resolve every entry in `roots` to file URIs and parse every document in
    every file into a ParsedRepository.

    An entry that can't be used at all (missing, not a directory, can't be listed
    or, for a URL, fetched) is reported via `on_unusable_entry`, or raises
    `UnusablePathEntryError` without that callback. A file that can't be read or
    parsed is reported via `on_error`. What is reported is skipped; it never aborts
    the rest of the scan. A document that parses
    but carries a field its `kind` doesn't recognize (typo, or a common
    aspect the entity registry doesn't permit on that kind) is reported via
    `on_unknown_fields` and still processed, ignoring only that field. A key
    repeated within one mapping is reported via `on_duplicate_key`; the document
    is still processed, with the last value. The hidden files that no entry of
    `roots` reads are reported once, all together, via `on_hidden_files_skipped`.

    Every parameter here is an independent, orthogonal knob (this repo's
    public loading entry point, exercised directly by ~25 test cases with
    varying subsets of them) -- the argument list is the interface, not
    accidental complexity, so grouping them into a bundle object would only
    add an indirection with no matching real-world grouping.
    """
    repository = ParsedRepository()
    root_list = [roots] if isinstance(roots, str | Path) else list(roots)

    seen_uris: set[str] = set()
    hidden_uris: list[str] = []
    for root in root_list:
        try:
            uris = discover_yaml_files(
                root, aws_connection=aws_connection, on_hidden_files_skipped=hidden_uris.extend
            )
        except UnusablePathEntryError as e:
            if on_unusable_entry is None:
                raise
            on_unusable_entry(os.fspath(root), str(e))
            continue

        for uri in uris:
            if uri in seen_uris:
                continue
            seen_uris.add(uri)

            if on_file_scanned is not None:
                on_file_scanned(uri)

            try:
                text = _read_uri_text(
                    uri, on_error, aws_connection, http_connection, max_input_file_bytes
                )
            except UnusablePathEntryError as e:
                if on_unusable_entry is None:
                    raise
                on_unusable_entry(uri, str(e))
                continue
            if text is None:
                continue

            _parse_uri_documents(
                uri, text, on_error, on_unknown_fields, on_duplicate_key, repository
            )

    if hidden_uris and on_hidden_files_skipped is not None:
        # Another entry may have read some of them, or skipped the same ones.
        read = {_file_identity(uri) for uri in seen_uris}
        skipped = {_file_identity(uri): uri for uri in hidden_uris}
        paths = [uri for identity, uri in skipped.items() if identity not in read]
        if paths:
            on_hidden_files_skipped(paths)

    return repository
