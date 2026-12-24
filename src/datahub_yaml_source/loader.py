"""Multi-document YAML parsing of every file of the `path` entries into a ParsedRepository."""

import logging
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, fields
from typing import Any

import yaml
from pydantic import ValidationError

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
from datahub_yaml_source.path_entries import (
    FileSizeExceededError,
    PathEntry,
    UnusablePathEntryError,
)

logger = logging.getLogger(__name__)

# Callback invoked for every document that fails to parse, and for every file
# that can't be read: (file_or_uri, message) -> None
OnErrorCallback = Callable[[str, str], None]

# Callback invoked for every entry that can't be used at all: (entry, cause) -> None
OnUnusableEntryCallback = Callable[[str, str], None]

# Callback invoked for every usable entry that holds no file to read: (entry) -> None
OnEmptyEntryCallback = Callable[[str], None]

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


def _read_text(
    entry: PathEntry, uri: str, on_error: OnErrorCallback, max_input_file_bytes: int | None
) -> str | None:
    """Read and UTF-8-decode one file of `entry`. Returns None (after reporting via
    `on_error`) if this file can't be read or is over the size cap. Raises
    `UnusablePathEntryError` if the whole entry turns out to be unusable."""
    try:
        return entry.read(uri, max_input_file_bytes).decode("utf-8")
    except UnusablePathEntryError:
        raise
    except FileSizeExceededError as e:
        on_error(uri, str(e))
    except Exception as e:
        on_error(uri, f"Failed to read file: {e}")
    return None


def load_repository(  # noqa: PLR0913, PLR0917
    entries: Iterable[PathEntry],
    on_error: OnErrorCallback,
    on_file_scanned: OnFileScannedCallback | None = None,
    on_unknown_fields: OnUnknownFieldsCallback | None = None,
    max_input_file_bytes: int | None = None,
    on_duplicate_key: OnDuplicateKeyCallback | None = None,
    on_hidden_files_skipped: OnHiddenFilesSkippedCallback | None = None,
    on_unusable_entry: OnUnusableEntryCallback | None = None,
    on_empty_entry: OnEmptyEntryCallback | None = None,
) -> ParsedRepository:
    """Parse every document in every file of `entries` into a ParsedRepository.

    An entry that can't be used at all is reported via `on_unusable_entry`, or raises
    `UnusablePathEntryError` without that callback. A usable entry that holds no file to
    read, or only hidden ones, is reported via `on_empty_entry`. A file that can't be
    read or parsed is reported via `on_error`. What is reported is skipped; it never
    aborts the rest of the scan. A document that parses but carries a field its `kind`
    doesn't recognize (typo, or a common aspect the entity registry doesn't permit on
    that kind) is reported via `on_unknown_fields` and still processed, ignoring only
    that field. A key repeated within one mapping is reported via `on_duplicate_key`;
    the document is still processed, with the last value. A file reached through several
    entries is read once. The hidden files that no entry reads are reported once, all
    together, via `on_hidden_files_skipped`.

    How to reach a file (credentials, checkout directory) belongs to its entry. What is
    left here is one callback per kind of finding, plus the size cap: independent
    knobs, used in varying subsets, that a bundle object would only hide.
    """
    repository = ParsedRepository()
    read: dict[str, PathEntry] = {}
    hidden: dict[str, str] = {}  # By file identity: entries may skip the same file.

    def load(entry: PathEntry) -> None:
        listing = entry.list_files()
        hidden.update({entry.file_identity(uri): uri for uri in listing.hidden})
        if not listing.files and on_empty_entry is not None:
            on_empty_entry(entry.location)
        for uri in listing.files:
            if uri in read:
                continue
            read[uri] = entry
            if on_file_scanned is not None:
                on_file_scanned(uri)
            text = _read_text(entry, uri, on_error, max_input_file_bytes)
            if text is not None:
                _parse_uri_documents(
                    uri, text, on_error, on_unknown_fields, on_duplicate_key, repository
                )

    for entry in entries:
        try:
            load(entry)
        except UnusablePathEntryError as e:
            if on_unusable_entry is None:
                raise
            on_unusable_entry(entry.location, str(e))

    if hidden and on_hidden_files_skipped is not None:
        # Another entry may have read some of them.
        read_identities = {entry.file_identity(uri) for uri, entry in read.items()}
        skipped = [uri for identity, uri in hidden.items() if identity not in read_identities]
        if skipped:
            on_hidden_files_skipped(skipped)

    return repository
