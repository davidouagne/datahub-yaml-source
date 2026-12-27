import functools
import logging
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.api.decorators import (
    SupportStatus,
    capability,
    config_class,
    platform_name,
    support_status,
)
from datahub.ingestion.api.source import (
    CapabilityReport,
    MetadataWorkUnitProcessor,
    SourceCapability,
    TestableSource,
    TestConnectionReport,
)
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.ingestion.api.workunit_processor import WorkunitProcessor
from datahub.ingestion.source.state.stale_entity_removal_handler import (
    auto_stale_entity_removal,
)
from datahub.ingestion.source.state.stateful_ingestion_base import (
    StatefulIngestionSourceBase,
)
from datahub.ingestion.workunit_processors import AutoStaleEntityRemovalProcessor
from pydantic import BaseModel

from datahub_yaml_source.commit_wait import commit_wait_for, deferred_aspects_last, would_wait
from datahub_yaml_source.credentials import (
    CREDENTIALS_CAPABILITY,
    check_credentials,
    check_credentials_from_env,
)
from datahub_yaml_source.dataset_references import DatasetReferenceCheck
from datahub_yaml_source.duplicate_entities import report_duplicate_entities
from datahub_yaml_source.emitted_urns import check_emitted_urns
from datahub_yaml_source.kinds import KINDS, Kind
from datahub_yaml_source.loader import ParsedRepository, load_repository
from datahub_yaml_source.minimum_server_version import filter_by_minimum_server_version
from datahub_yaml_source.path_entries import UnusablePathEntryError
from datahub_yaml_source.release import (
    FrozenVersionCheck,
    Release,
    add_frozen_versions,
    check_release_preview,
    check_release_sink,
    frozen_version_check,
)
from datahub_yaml_source.server_version import check_server_version
from datahub_yaml_source.sink import check_deferred_aspects_sink, read_sink, run_writes
from datahub_yaml_source.stale_removal import YamlStaleEntityRemovalHandler
from datahub_yaml_source.urns import ReferenceIndex, by_urn, dataset_urn
from datahub_yaml_source.yaml_source_config import YamlSourceConfig
from datahub_yaml_source.yaml_source_report import YamlSourceReport

logger = logging.getLogger(__name__)

UNUSABLE_ENTRY_ERROR = "Unusable path entry under fail_on_unresolved_reference"
DOCUMENT_PROBLEMS_ERROR = "Document problems under fail_on_unresolved_reference"


@platform_name("YAML Metadata")
@config_class(YamlSourceConfig)
@support_status(SupportStatus.ALPHA)
@capability(SourceCapability.SCHEMA_METADATA, "Enabled by default via DATASET documents")
@capability(SourceCapability.CONTAINERS, "Enabled by default via CONTAINER documents")
@capability(SourceCapability.LINEAGE_COARSE, "Fully declared in YAML, no SQL parsing involved")
@capability(SourceCapability.LINEAGE_FINE, "Fully declared in YAML via fineGrainedLineages")
@capability(SourceCapability.OWNERSHIP, "Enabled by default via 'owners' fields")
@capability(SourceCapability.TAGS, "Enabled by default via TAG documents and 'tags' references")
@capability(
    SourceCapability.DOMAINS, "Enabled by default via DOMAIN documents and 'domains' references"
)
@capability(
    SourceCapability.GLOSSARY_TERMS,
    "Enabled by default via GLOSSARY_TERM documents and 'glossaryTerms' references",
)
@capability(SourceCapability.DESCRIPTIONS, "Enabled by default via 'description' fields")
@capability(
    SourceCapability.PLATFORM_INSTANCE, "Enabled via 'instance' fields on DATASET/CONTAINER"
)
@capability(
    SourceCapability.DATA_PROFILING,
    "Via 'aspectName: DATASET_PROFILE' raw-aspect passthrough documents",
)
@capability(
    SourceCapability.USAGE_STATS,
    "Via 'aspectName: DATASET_USAGE_STATISTICS' raw-aspect passthrough documents",
)
@capability(
    SourceCapability.OPERATION_CAPTURE,
    "Via 'aspectName: OPERATION' raw-aspect passthrough documents",
)
@capability(SourceCapability.DELETION_DETECTION, "Enabled via stateful ingestion")
@capability(SourceCapability.TEST_CONNECTION, "Enabled by default")
class YamlSource(StatefulIngestionSourceBase, TestableSource):
    """DataHub source that reads a directory tree of declarative YAML metadata
    files ("metadata as code") and emits the DataHub entities they describe:
    data platforms, tags, glossary terms, structured properties, domains,
    applications, containers, datasets, data products, pipelines, pipeline
    run history, and data quality assertions.

    This source has no connection of its own -- every platform, environment,
    and instance is declared per-entity inside the YAML files themselves.
    """

    config: YamlSourceConfig
    report: YamlSourceReport

    def __init__(self, config: YamlSourceConfig, ctx: PipelineContext) -> None:
        # StatefulIngestionSourceBase.__init__ is hardcoded to
        # StatefulIngestionConfigBase[StatefulIngestionConfig] rather than
        # being itself generic; YamlSourceConfig's narrower
        # StatefulIngestionConfigBase[StatefulStaleMetadataRemovalConfig] is
        # a real subtype (StatefulStaleMetadataRemovalConfig subclasses
        # StatefulIngestionConfig) but Python's invariant Generic can't
        # express that across the call boundary.
        super().__init__(config, ctx)  # type: ignore[arg-type]
        self.config = config
        self.report = YamlSourceReport()
        self.server_minor = check_server_version(
            ctx.graph.server_config if ctx.graph is not None else None,
            self.report,
            strict=config.strict_version,
        )
        if config.check_credentials:
            check_credentials(ctx.graph, self.report)
        self._dataset_reference_check: DatasetReferenceCheck | None = None  # Set on each run.
        self.frozen_version_check: FrozenVersionCheck | None = None
        if config.release_version is not None:
            check_release_preview(ctx)
            check_release_sink(ctx.pipeline_config)
            self.frozen_version_check = frozen_version_check(ctx, self.report)

    @classmethod
    def create(cls, config_dict: dict[str, Any], ctx: PipelineContext) -> "YamlSource":
        config = YamlSourceConfig.model_validate(config_dict)
        return cls(config, ctx)

    def get_report(self) -> YamlSourceReport:
        return self.report

    def get_excluded_workunit_processors(self) -> list[str | type[WorkunitProcessor[Any]]]:
        # get_workunit_processors adds this source's own in its place.
        return [AutoStaleEntityRemovalProcessor]

    def get_workunit_processors(self) -> list[MetadataWorkUnitProcessor | None]:
        # First, so the later processors (auto status aspect, workunit
        # counts, stale entity removal) only ever see what is emitted.
        minimum_server_version = functools.partial(
            filter_by_minimum_server_version,
            server_minor=self.server_minor,
            report=self.report,
        )
        # After DataHub's other processors, where its own stale entity removal runs.
        stale_removal = functools.partial(
            auto_stale_entity_removal,
            YamlStaleEntityRemovalHandler(self.state_provider, self.report, self.config, self.ctx),
        )
        # Last, so it sees the stream once DataHub's processors are done with it:
        # some hold work units back (browse paths group them by URN), and a Commit
        # wait started before they let go would wait for aspects still inside.
        deferred_aspects = functools.partial(
            deferred_aspects_last,
            commit_wait=commit_wait_for(
                self.ctx,
                self.config.commit_wait_seconds,
                read_sink(self.ctx.pipeline_config),
                self.report,
            ),
        )
        return [
            minimum_server_version,
            *super().get_workunit_processors(),
            stale_removal,
            deferred_aspects,
        ]

    def _load_repository(self, checkout_dir: Path | None = None) -> ParsedRepository:
        def on_unusable_entry(entry: str, cause: str) -> None:
            self.report.report_unusable_path_entry(entry, cause)
            if self.config.fail_on_unresolved_reference:
                raise ConfigurationError(f"{UNUSABLE_ENTRY_ERROR}: {entry}: {cause}")

        def on_error(path: str, message: str) -> None:
            self.report.report_document_parse_failure(path, message)
            self._fail_on_document_problems()

        def on_file_scanned(path: str) -> None:
            self.report.files_scanned += 1

        def on_unknown_fields(path: str, kind: str, field_names: list[str]) -> None:
            message = f"{path}: kind={kind} unexpected field(s): {sorted(field_names)}"
            self.report.report_unknown_fields(message)
            self._fail_on_document_problems()

        def on_duplicate_key(path: str, key: str, line: int, first_line: int) -> None:
            message = f"{path}:{line}: key '{key}' already set on line {first_line}"
            self.report.report_duplicate_key(message)
            self._fail_on_document_problems()

        return load_repository(
            self.config.path_entries(checkout_dir),
            on_error=on_error,
            on_file_scanned=on_file_scanned,
            on_unknown_fields=on_unknown_fields,
            on_duplicate_key=on_duplicate_key,
            on_hidden_files_skipped=self.report.report_hidden_files_skipped,
            max_input_file_bytes=self.config.max_input_file_bytes,
            on_unusable_entry=on_unusable_entry,
            on_empty_entry=self.report.report_empty_path_entry,
        )

    def _load_repository_maybe_from_git(self) -> ParsedRepository | None:
        """Clone `git_info` into a temp dir (if configured) and load the repository.

        Unlike a lazy file-by-file scan, `_load_repository` fully reads and
        parses every YAML file into an in-memory `ParsedRepository` before
        returning -- so the checkout only needs to stay on disk for the
        duration of this call, not for the lifetime of the (lazy)
        `get_workunits_internal` generator.
        """
        if self.config.git_info is None:
            return self._load_repository()

        # A checkout that can't be deleted (on Windows, a file still in use) must not
        # hide what the run has to say.
        with tempfile.TemporaryDirectory(
            prefix="yaml_source_git_", ignore_cleanup_errors=True
        ) as tmp_dir:
            # Only the clone: an error found while loading is not a clone failure.
            try:
                checkout_dir = self.config.git_info.clone(tmp_path=tmp_dir)
            except Exception as e:
                self.report.failure(
                    title="Failed to clone git_info repository",
                    message="Could not shallow-clone the configured git repository. "
                    "Check 'repo', branch/commit, and deploy key configuration. "
                    "Requires the 'git' extra: pip install datahub-yaml-source[git].",
                    exc=e,
                )
                return None
            self.report.git_checkout = str(checkout_dir)
            return self._load_repository(checkout_dir)

    def get_workunits_internal(self) -> Iterable[MetadataWorkUnit]:
        repository = self._load_repository_maybe_from_git()
        if repository is None:
            return
        sink = read_sink(self.ctx.pipeline_config)
        wait_seconds = self.config.commit_wait_seconds
        check_deferred_aspects_sink(
            sink,
            repository,
            self.report,
            would_wait=would_wait(self.ctx.graph, wait_seconds, sink),
            # A dry run writes nothing: it shows the warning, never fails.
            strict=self.config.strict_version and run_writes(self.ctx),
        )
        report_duplicate_entities(repository, self.report)
        index = ReferenceIndex(repository, self.config.external_datasets)
        self._dataset_reference_check = DatasetReferenceCheck(index, self.report)

        stream: Iterable[MetadataWorkUnit] = self._all_workunits(repository, index)
        if self.config.fail_on_unresolved_reference:
            # Build everything before the first work unit leaves the source, so a
            # Document problem fails the run with nothing written.
            stream = list(stream)
        self._fail_on_document_problems()
        if self.config.release_version is not None:
            # Wraps the stream here, not in get_workunit_processors: the frozen
            # copies must go through those processors too (minimum server
            # version, auto status, stale entity removal).
            stream = add_frozen_versions(
                stream,
                by_urn(dataset_urn, repository.datasets),
                Release(self.config.release_version, self.config.current_version_label),
                self.report,
                self.frozen_version_check,
            )
        yield from stream

    def _fail_on_document_problems(self) -> None:
        """The strict rule. Applied after each problem found while loading, so that the
        run stops at the first one, then once everything is built, to list them all."""
        problems = self.report.document_problems
        if self.config.fail_on_unresolved_reference and problems:
            raise ConfigurationError(f"{DOCUMENT_PROBLEMS_ERROR}: " + "; ".join(problems))

    def _all_workunits(
        self, repository: ParsedRepository, index: ReferenceIndex
    ) -> Iterable[MetadataWorkUnit]:
        for kind in KINDS:
            documents = getattr(repository, kind.documents)
            for doc in documents if kind.sort is None else kind.sort(documents):
                self.report.count_scanned(kind.counter)
                yield from self._safe_build(kind, doc, index)
        if self._dataset_reference_check is not None:
            self._dataset_reference_check.report_summary()

    def _safe_build(
        self, kind: Kind[Any], doc: BaseModel, index: ReferenceIndex
    ) -> Iterable[MetadataWorkUnit]:
        """Run a builder, converting any failure into a reported warning instead
        of aborting the whole ingestion (one bad document shouldn't take down
        everything else). The document's work units are released only once its
        builder has finished and their URNs are checked, so a document that fails
        emits nothing."""
        described = f"{kind.name} '{kind.name_of(doc)}'"
        try:
            if self._dataset_reference_check is not None:
                self._dataset_reference_check.check(doc, described)
            workunits = list(kind.build(doc, index, self.report))
            check_emitted_urns(workunits)
        except Exception as e:
            self.report.report_failed_build(f"{described}: {e}", e)
            return
        yield from workunits

    @staticmethod
    def test_connection(config_dict: dict[str, Any]) -> TestConnectionReport:
        test_report = TestConnectionReport()
        try:
            config = YamlSourceConfig.model_validate(config_dict)

            credentials = check_credentials_from_env() if config.check_credentials else None
            if credentials is not None:
                test_report.capability_report = {CREDENTIALS_CAPABILITY: credentials}

            if config.git_info is None:
                test_report.basic_connectivity = YamlSource._check_path_entries(config)
                return test_report

            with tempfile.TemporaryDirectory(
                prefix="yaml_source_git_test_", ignore_cleanup_errors=True
            ) as tmp_dir:
                try:
                    checkout_dir = config.git_info.clone(tmp_path=tmp_dir)
                except Exception as e:
                    test_report.basic_connectivity = CapabilityReport(
                        capable=False, failure_reason=f"Could not clone git_info repository: {e}"
                    )
                    return test_report
                test_report.basic_connectivity = YamlSource._check_path_entries(
                    config, checkout_dir
                )
        except Exception as e:
            test_report.basic_connectivity = CapabilityReport(capable=False, failure_reason=str(e))

        return test_report

    @staticmethod
    def _check_path_entries(
        config: YamlSourceConfig, checkout_dir: Path | None = None
    ) -> CapabilityReport:
        problems = []
        for entry in config.path_entries(checkout_dir):
            try:
                entry.check()
            except UnusablePathEntryError as e:
                problems.append(f"{entry}: {e}")
        if problems:
            return CapabilityReport(capable=False, failure_reason="; ".join(problems))
        return CapabilityReport(capable=True)
