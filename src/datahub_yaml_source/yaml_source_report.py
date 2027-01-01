from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import assert_never

from datahub.ingestion.source.state.stale_entity_removal_handler import (
    StaleEntityRemovalSourceReport,
)
from datahub.utilities.lossy_collections import LossyList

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
from datahub_yaml_source.models import COLUMN_TYPES

_HIDDEN_FILES_SAMPLE = 5

_STRICT_HINT = "'fail_on_unresolved_reference: true' fails the run instead."


def _describe_value(value: AmbiguousValue | NumberInAnotherBase) -> str:
    if isinstance(value, NumberInAnotherBase):
        return (
            f"line {value.line}: '{value.path}: {value.written}' is read as the number "
            f"{value.read}: quote it, or write the number in base 10"
        )
    return f"line {value.line}: {_describe_ambiguous(value, 'emitted')}"


def _written(key: str, written: str | None) -> str:
    # An empty value leaves nothing after the key.
    return f"'{key}: {written or ''}".rstrip() + "'"


def _describe_ambiguous(value: AmbiguousValue, verb: str) -> str:
    if value.written is None:
        return (
            f"'{value.key}' is a list or a mapping, {verb} as \"{value.emitted}\": write it as text"
        )
    return f"{_written(value.key, value.written)} is {verb} as '{value.emitted}': quote it"


def _describe_structured_value(
    value: StructuredValueFinding,
) -> str:
    """Says 'read', not 'emitted': most of these values aren't emitted."""
    match value:
        case AmbiguousValue():
            text = _describe_ambiguous(value, "read")
        case MistypedValue(_, key, written, emitted, "number" | "date" as value_type):
            advice = (
                "write a number, without quotes"
                if value_type == "number"
                else "write it as YYYY-MM-DD"
            )
            found = (
                f"'{key}' is a list or a mapping"
                if written is None
                else f"{_written(key, written)} is read as '{emitted}'"
            )
            text = f"{found}, but '{key}' is a {value_type}: {advice}"
        case MistypedValue(_, key, written, emitted, value_type):
            text = (
                f"{_written(key, written)} is read as the number {emitted}, "
                f"but '{key}' is a {value_type}: quote it"
            )
        case NotAllowedValue(_, key, written, emitted, allowed, count):
            read = "" if emitted == written else f", read as {emitted},"
            sample = f" (the first {len(allowed)} of {count})" if count > len(allowed) else ""
            text = (
                f"{_written(key, written)}{read} isn't one of the allowed values of '{key}': "
                f"{', '.join(allowed)}{sample}"
            )
        case TooManyValues(_, key, count):
            text = (
                f"'{key}' has {count} values, but it is SINGLE: keep one, or declare it with "
                "'cardinality: MULTIPLE'"
            )
        case _:
            assert_never(value)
    return f"line {value.line}: {text}"


@dataclass
class YamlSourceReport(StaleEntityRemovalSourceReport):
    files_scanned: int = 0
    hidden_files_skipped: LossyList[str] = field(default_factory=LossyList)
    # Release runs writing to a server (issue #209): frozen versions whose versionProperties
    # were already settled (not written again), and stuck ones unlinked then written again.
    release_versions_settled: int = 0
    release_versions_repaired: int = 0
    # Commit wait (ADR-0009): time waited, datasets and properties confirmed,
    # and the URNs of those still not visible when the wait stopped.
    commit_wait_seconds: float = 0.0
    commit_wait_confirmed: int = 0
    commit_wait_not_visible: LossyList[str] = field(default_factory=LossyList)
    git_checkout: str | None = None

    # One per kind, as `kinds.KINDS` declares them.
    platforms_scanned: int = 0
    tags_scanned: int = 0
    glossary_nodes_scanned: int = 0
    glossary_terms_scanned: int = 0
    structured_properties_scanned: int = 0
    domains_scanned: int = 0
    applications_scanned: int = 0
    containers_scanned: int = 0
    datasets_scanned: int = 0
    charts_scanned: int = 0
    dashboards_scanned: int = 0
    queries_scanned: int = 0
    incidents_scanned: int = 0
    documents_scanned: int = 0
    ml_feature_tables_scanned: int = 0
    ml_features_scanned: int = 0
    ml_primary_keys_scanned: int = 0
    ml_model_groups_scanned: int = 0
    ml_models_scanned: int = 0
    semantic_models_scanned: int = 0
    metrics_scanned: int = 0
    repositories_scanned: int = 0
    apis_scanned: int = 0
    agent_skills_scanned: int = 0
    ai_agents_scanned: int = 0
    services_scanned: int = 0
    data_products_scanned: int = 0
    data_flows_scanned: int = 0
    data_jobs_scanned: int = 0
    data_process_instances_scanned: int = 0
    assertions_scanned: int = 0
    raw_aspects_scanned: int = 0

    documents_failed_to_parse: int = 0
    dangling_references: LossyList[str] = field(default_factory=LossyList)
    unknown_fields: LossyList[str] = field(default_factory=LossyList)
    ambiguous_values: LossyList[str] = field(default_factory=LossyList)
    invalid_structured_values: LossyList[str] = field(default_factory=LossyList)
    duplicate_keys: LossyList[str] = field(default_factory=LossyList)
    duplicate_entities: LossyList[str] = field(default_factory=LossyList)
    duplicate_events: LossyList[str] = field(default_factory=LossyList)
    duplicate_columns: LossyList[str] = field(default_factory=LossyList)
    unknown_columns: LossyList[str] = field(default_factory=LossyList)
    unknown_column_types: LossyList[str] = field(default_factory=LossyList)
    skipped_column_links: LossyList[str] = field(default_factory=LossyList)
    failed_builds: LossyList[str] = field(default_factory=LossyList)
    # Every Document problem, in full: the lists above keep only a sample, and a
    # strict run lists them all. Not serialized (leading _).
    _document_problems: list[str] = field(default_factory=list)
    # Every unusable path entry, for a strict run too: not Document problems.
    _unusable_path_entries: list[str] = field(default_factory=list)

    # The entities and columns whose structured properties aren't emitted. Not serialized.
    _left_out: set[str] = field(default_factory=set)

    @property
    def left_out(self) -> frozenset[str]:
        """The URNs of the entities and columns with an aspect that isn't emitted for a Document
        problem: if it was their only one, they look removed from the tree. Without the
        kinds built with the SDK, which always emit another one."""
        return frozenset(self._left_out)

    def record_left_out(self, urn: str) -> None:
        self._left_out.add(urn)

    @property
    def document_problems(self) -> list[str]:
        """Every Document problem, found while loading or building, in the order found."""
        return list(self._document_problems)

    @property
    def unusable_path_entries(self) -> list[str]:
        """Every unusable path entry, with its cause, in the order found."""
        return list(self._unusable_path_entries)

    @property
    def has_failed_documents(self) -> bool:
        """Whether a document failed to parse or build, and so emitted nothing."""
        return self.documents_failed_to_parse > 0 or len(self.failed_builds) > 0

    def count_scanned(self, counter: str) -> None:
        setattr(self, counter, getattr(self, counter) + 1)

    def record_loading_finding(self, finding: LoadingFinding) -> None:
        """Count or report one thing found while loading. The only way in for them, so what
        each one means to the user is decided here."""
        match finding:
            case FileScanned():
                self.files_scanned += 1
            case ParseFailure(uri, cause):
                self._report_document_parse_failure(f"{uri}: {cause}")
            case UnknownFields(uri, document, paths):
                self._report_unknown_fields(f"{uri}: {document} unexpected field(s): {list(paths)}")
            case UnusedFields(uri, document, unused_by, paths):
                self._report_unknown_fields(
                    f"{uri}: {document} field(s) not used by {unused_by}: {list(paths)}"
                )
            case AmbiguousValues(uri, document, values):
                described = "; ".join(_describe_value(value) for value in values)
                self._report_ambiguous_values(f"{uri}: {document} {described}")
            case InvalidStructuredValues(uri, document, values, left_out):
                parts = [_describe_structured_value(value) for value in values]
                if left_out:
                    parts.append(f"not emitted: {', '.join(left_out)}")
                self._report_invalid_structured_values(f"{uri}: {document} {'; '.join(parts)}")
            case DuplicateKey(uri, key, line, first_line):
                self._report_duplicate_key(
                    f"{uri}:{line}: key '{key}' already set on line {first_line}"
                )
            case HiddenFilesSkipped(uris):
                self._report_hidden_files_skipped(uris)
            case UnusableEntry(entry, cause):
                self._report_unusable_path_entry(f"{entry}: {cause}")
            case EmptyEntry(entry):
                self._report_empty_path_entry(entry)
            case _:
                assert_never(finding)

    def _report_hidden_files_skipped(self, paths: Sequence[str]) -> None:
        """Not a Document problem: these files are rarely metadata."""
        for path in paths:
            self.hidden_files_skipped.append(path)
        self.info(
            title="Hidden files skipped",
            message="YAML files whose name, or a directory above them in the scanned tree, "
            "starts with '.' were not read, such as those of '.github'. If a hidden "
            "directory holds metadata, add it to 'path'.",
            context=f"{len(paths)} file(s), e.g. {', '.join(paths[:_HIDDEN_FILES_SAMPLE])}",
        )

    def _report_unusable_path_entry(self, context: str) -> None:
        """Not a Document problem: it isn't about a document. A failure, not a warning:
        everything the entry holds is missing from the run, and a failure also keeps
        stale entity removal from taking it for removed."""
        self._unusable_path_entries.append(context)
        self.failure(
            title="Unusable path entry",
            message="An entry in 'path' can't be used, so nothing was read from it. Check "
            "for typos, and that this process may read it. Under WSL, Windows paths "
            "must be given as '/mnt/c/...' rather than 'C:\\...'.",
            context=context,
        )

    def _report_empty_path_entry(self, entry: str) -> None:
        """Neither a Document problem nor an unusable entry: deleting the last file of an
        entry can be intended. So it doesn't hold back stale entity removal, only explains
        it: the saved state doesn't say which entry an entity came from, and one empty
        entry would block every removal for as long as it stays in 'path'."""
        self.warning(
            title="No YAML files found",
            message="An entry in 'path' holds no '*.yml' / '*.yaml' file to read (hidden "
            "files are skipped). With stateful ingestion on, the entities that an earlier "
            "run emitted from it may be removed as stale. If that isn't intended, put the "
            "files back: the next run emits their entities again.",
            context=entry,
        )

    def _report_document_parse_failure(self, context: str) -> None:
        self.documents_failed_to_parse += 1
        self._record_document_problem(
            None,  # Only counted: no field of the report samples them.
            context,
            title="Failed to parse YAML document",
            message="A document in a scanned file could not be parsed and was skipped.",
        )

    def report_dangling_reference(self, context: str) -> None:
        self._record_document_problem(
            self.dangling_references,
            context,
            title="Reference to an undeclared entity",
            message="A document references an entity (tag, domain, glossary term or "
            "node, application, structured property, container or dataset) "
            "that was never declared as its own document anywhere in the "
            "scanned files. The association is still emitted using the computed "
            "URN, but double check for a typo or a missing file. A dataset that another "
            f"source ingests can be listed in 'external_datasets'. {_STRICT_HINT}",
        )

    def report_undeclared_datasets(self, context: str) -> None:
        """Not a Document problem: another source may ingest these datasets."""
        self.info(
            title="References to undeclared datasets",
            message="Documents refer to datasets declared nowhere in the scanned files. "
            "They may be ingested by another source, or be mistakes. Set "
            "'external_datasets' to the ones you expect ('[]' for none) to have every "
            "other one reported.",
            context=context,
        )

    def report_duplicate_entity(self, context: str) -> None:
        self._record_document_problem(
            self.duplicate_entities,
            context,
            title="Entity declared by several documents",
            message="Several documents declare the same entity. None of them is dropped, "
            "but the last one wins for the aspects they share: what the earlier ones "
            f"say there is lost. Merge them into one document. {_STRICT_HINT}",
        )

    def report_duplicate_event(self, context: str) -> None:
        self._record_document_problem(
            self.duplicate_events,
            context,
            title="Events that DataHub can't tell apart",
            message="Several events of one entity have the same time, partition, 'messageId' and "
            "'eventGranularity'. They are all emitted, but DataHub keeps only the last one, "
            "whatever their other fields say. Remove the others, or give each one its own time "
            f"or, where the aspect has one, its own 'messageId'. {_STRICT_HINT}",
        )

    def report_duplicate_columns(self, context: str) -> None:
        self._record_document_problem(
            self.duplicate_columns,
            context,
            title="Column declared more than once in a dataset",
            message="A dataset declares several columns with the same 'fieldPath'. Its schema "
            "keeps only the first one: what the others say there, such as their type or their "
            "description, is lost. For the metadata of the column itself, such as its tags, the "
            f"last one wins. Keep one declaration per column. {_STRICT_HINT}",
        )

    def report_unknown_columns(self, context: str) -> None:
        self._record_document_problem(
            self.unknown_columns,
            context,
            title="Unknown column of a declared dataset",
            message="A document names a column that isn't in the schema its dataset "
            "declares in the scanned files. The metadata is still emitted, for a column "
            f"that doesn't exist: check for a typo or a renamed column. {_STRICT_HINT}",
        )

    def report_unknown_column_types(self, context: str) -> None:
        self._record_document_problem(
            self.unknown_column_types,
            context,
            title="Unknown column type",
            message=f"A column has a type that isn't one of: {', '.join(COLUMN_TYPES)}. It is "
            "emitted with no type (NullType). Use one of these, and put the type of the source "
            "system, such as varchar, in 'nativeDataType' ('nativeType' in an assertion). "
            f"{_STRICT_HINT}",
        )

    def report_skipped_column_link(self, context: str) -> None:
        self._record_document_problem(
            self.skipped_column_links,
            context,
            title="Column logicalParent skipped",
            message="A column-level logicalParent was not emitted. Either its dataset "
            "declares no dataset-level logicalParent, so the column has no logical "
            "model to refer to, or it names a column its declared logical model "
            "doesn't have, which DataHub would reject with 422 along with every "
            f"other aspect of the same batch. Fix the mapping. {_STRICT_HINT}",
        )

    def report_failed_build(self, context: str, exc: Exception) -> None:
        self._record_document_problem(
            self.failed_builds,
            context,
            title="Failed to build entity",
            message="A document could not be translated into DataHub metadata and was skipped. "
            f"{_STRICT_HINT}",
            exc=exc,
        )

    def report_entities_kept_from_stale_removal(self, count: int) -> None:
        """Not a Document problem: it follows from the failed documents, already reported."""
        self.warning(
            title="Kept entities the source skipped from stale entity removal",
            message="Entities of the previous run that this run didn't emit were kept instead "
            "of being soft-deleted, because a document failed to parse or build. What is "
            "really gone is removed by the next run without a failed document.",
            context=f"entities kept: {count}",
        )

    def _record_document_problem(
        self,
        samples: LossyList[str] | None,
        context: str,
        *,
        title: str,
        message: str,
        exc: Exception | None = None,
    ) -> None:
        """Record a Document problem: sampled for the report, in full for a strict run,
        and warned about. Every one goes through here; what a strict run does about them
        is up to `YamlSource`."""
        if samples is not None:
            samples.append(context)
        self._document_problems.append(context)
        self.warning(
            title=title,
            message=message,
            context=context,
            exc=exc,
        )

    def _report_duplicate_key(self, context: str) -> None:
        self._record_document_problem(
            self.duplicate_keys,
            context,
            title="Duplicate key in a YAML document",
            message="A key appears more than once in the same YAML mapping. Only "
            "its last value was kept: the earlier ones are lost. Remove the "
            "repeated key or, if two documents were merged by mistake, add the "
            "missing '---' between them. Set 'fail_on_unresolved_reference: "
            "true' to turn this into a hard error instead.",
        )

    def _report_unknown_fields(self, context: str) -> None:
        self._record_document_problem(
            self.unknown_fields,
            context,
            title="Unrecognized field on a document",
            message="A document has a field, at any depth, that is either misspelled or not "
            "valid there (at the top level, DataHub's entity registry may not permit "
            "that aspect on that entity type, and an assertion uses only the fields of "
            "its own type). The rest of the document was still processed. Set "
            "'fail_on_unresolved_reference: true' to turn this into a hard "
            "error instead.",
        )

    def _report_ambiguous_values(self, context: str) -> None:
        self._record_document_problem(
            self.ambiguous_values,
            context,
            title="Value rewritten by YAML",
            message="A value isn't emitted as it is written, for lack of quotes. In any field, "
            "YAML reads a number with a leading zero, '0x', '0b' or colons in base 8, 16, 2 or "
            "60. In 'properties', 'hyperParameters', 'customProperties', 'nativeResults' and "
            "'distinctValueFrequencies', whose values are texts, it also rewrites other "
            "numbers, booleans, dates and empty values, and a list or a mapping isn't a text "
            f"either. {_STRICT_HINT}",
        )

    def _report_invalid_structured_values(self, context: str) -> None:
        self._record_document_problem(
            self.invalid_structured_values,
            context,
            title="Invalid value of a structured property",
            message="A structured property can't have a boolean, an empty value or a mapping, "
            "and its values must match what the scanned files declare: its 'valueType' (a number "
            "for 'number', YYYY-MM-DD for 'date', text for the others), its 'allowedValues' "
            "and its 'cardinality'. "
            "DataHub would refuse such a value, and the structured properties of other entities "
            "with it. So none of the structured properties of that entity or column was emitted: "
            "DataHub keeps those it has. The context then says 'not emitted'. Otherwise, the value "
            "was still emitted: its property is declared nowhere in the scanned files, or it is a "
            f"date with a time that YAML rewrites for lack of quotes. {_STRICT_HINT}",
        )
