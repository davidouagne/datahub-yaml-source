import functools
import logging
from collections.abc import Iterable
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

from datahub_yaml_source.catalog import DataHubCatalog
from datahub_yaml_source.commit_wait import CommitWait, deferred_aspects_last
from datahub_yaml_source.compiling import compile_documents
from datahub_yaml_source.credentials import (
    CREDENTIALS_CAPABILITY,
    check_credentials,
    check_credentials_from_env,
)
from datahub_yaml_source.deferred_aspects import check_deferred_aspects
from datahub_yaml_source.delivery import read_delivery
from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import LoadingFinding
from datahub_yaml_source.minimum_server_version import filter_by_minimum_server_version
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.path_entries import PathEntry, UnusablePathEntryError
from datahub_yaml_source.release import (
    FrozenVersionCheck,
    Release,
    add_frozen_versions,
    check_release_delivery,
)
from datahub_yaml_source.server_version import check_server_version
from datahub_yaml_source.stale_removal import YamlStaleEntityRemovalHandler
from datahub_yaml_source.urns import by_urn, dataset_urn
from datahub_yaml_source.yaml_source_config import GitCloneError, YamlSourceConfig
from datahub_yaml_source.yaml_source_report import YamlSourceReport

logger = logging.getLogger(__name__)

_NOTHING_WRITTEN = (
    "nothing was written ('fail_on_unresolved_reference: false' turns strict mode off)"
)
UNUSABLE_ENTRY_ERROR = f"Unusable path entry, so {_NOTHING_WRITTEN}"
DOCUMENT_PROBLEMS_ERROR = f"Document problems, so {_NOTHING_WRITTEN}"


@platform_name("YAML Metadata")
@config_class(YamlSourceConfig)
@support_status(SupportStatus.BETA)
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
    "Via 'aspectName: DATASET_PROFILE' raw aspect documents",
)
@capability(
    SourceCapability.USAGE_STATS,
    "Via 'aspectName: DATASET_USAGE_STATISTICS' raw aspect documents",
)
@capability(
    SourceCapability.OPERATION_CAPTURE,
    "Via 'aspectName: OPERATION' raw aspect documents",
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
        self.delivery = read_delivery(ctx, config.commit_wait_seconds)
        self.server_minor = check_server_version(
            ctx.graph.server_config if ctx.graph is not None else None,
            self.report,
            strict=config.strict_version,
        )
        if config.check_credentials:
            check_credentials(ctx.graph, self.report)
        self.frozen_version_check: FrozenVersionCheck | None = None
        if config.release_version is not None:
            check_release_delivery(self.delivery)
            if (graph := self.delivery.frozen_versions_graph) is not None:
                self.frozen_version_check = FrozenVersionCheck(DataHubCatalog(graph), self.report)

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
        graph = self.delivery.commit_wait_graph
        deferred_aspects = functools.partial(
            deferred_aspects_last,
            commit_wait=(
                None
                if graph is None
                else CommitWait(DataHubCatalog(graph), self.config.commit_wait_seconds, self.report)
            ),
        )
        return [
            minimum_server_version,
            *super().get_workunit_processors(),
            stale_removal,
            deferred_aspects,
        ]

    def _load_repository(self) -> ParsedRepository | None:
        """Read and parse every YAML file; None when `git_info` can't be cloned.

        Unlike a lazy file-by-file scan, this returns with everything in memory, so the
        checkout only needs to stay on disk for the duration of this call, not for the
        lifetime of the (lazy) `get_workunits_internal` generator.
        """

        def record(finding: LoadingFinding) -> None:
            self.report.record_loading_finding(finding)
            self._fail_strict_run()

        try:
            with self.config.open_path_entries() as opened:
                if opened.checkout is not None:
                    self.report.git_checkout = str(opened.checkout)
                return load_repository(opened.entries, record, self.config.max_input_file_bytes)
        except GitCloneError as e:
            self.report.failure(
                title="Failed to clone git_info repository",
                message="Could not shallow-clone the configured git repository. "
                "Check 'repo', branch/commit, and deploy key configuration. "
                "Requires the 'git' extra: pip install datahub-yaml-source[git].",
                exc=e.__cause__,
            )
            return None

    def get_workunits_internal(self) -> Iterable[MetadataWorkUnit]:
        repository = self._load_repository()
        if repository is None:
            return
        check_deferred_aspects(
            self.delivery, repository, self.report, strict=self.config.strict_version
        )
        stream: Iterable[MetadataWorkUnit] = compile_documents(
            repository, self.config.external_datasets, self.report
        )
        if self.config.fail_on_unresolved_reference:
            # Compile everything before the first work unit leaves the source, so a
            # Document problem fails the run with nothing written.
            stream = list(stream)
        self._fail_strict_run()
        if self.config.release_version is not None:
            # Wraps the stream here, not in get_workunit_processors: the frozen
            # copies must go through those processors too (minimum server
            # version, auto status, browse paths, stale entity removal).
            stream = add_frozen_versions(
                stream,
                by_urn(dataset_urn, repository.datasets),
                Release(self.config.release_version, self.config.current_version_label),
                self.report,
                self.frozen_version_check,
            )
        yield from stream

    def _fail_strict_run(self) -> None:
        """The strict rule: an unusable path entry or a Document problem fails the run.
        Applied after each thing found while loading, so that the run stops at the first
        one, then once everything is compiled, to list them all."""
        if not self.config.fail_on_unresolved_reference:
            return
        if entries := self.report.unusable_path_entries:
            raise ConfigurationError(f"{UNUSABLE_ENTRY_ERROR}: " + "; ".join(entries))
        if problems := self.report.document_problems:
            raise ConfigurationError(f"{DOCUMENT_PROBLEMS_ERROR}: " + "; ".join(problems))

    @staticmethod
    def test_connection(config_dict: dict[str, Any]) -> TestConnectionReport:
        test_report = TestConnectionReport()
        try:
            config = YamlSourceConfig.model_validate(config_dict)

            credentials = check_credentials_from_env() if config.check_credentials else None
            if credentials is not None:
                test_report.capability_report = {CREDENTIALS_CAPABILITY: credentials}

            with config.open_path_entries() as opened:
                test_report.basic_connectivity = YamlSource._check_path_entries(opened.entries)
        except Exception as e:  # A GitCloneError too: its message says what failed.
            test_report.basic_connectivity = CapabilityReport(capable=False, failure_reason=str(e))

        return test_report

    @staticmethod
    def _check_path_entries(entries: Iterable[PathEntry]) -> CapabilityReport:
        problems = []
        for entry in entries:
            try:
                entry.check()
            except UnusablePathEntryError as e:
                problems.append(f"{entry}: {e}")
        if problems:
            return CapabilityReport(capable=False, failure_reason="; ".join(problems))
        return CapabilityReport(capable=True)
