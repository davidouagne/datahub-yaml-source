"""Stale entity removal that keeps what a Document problem left out.

A failed document emits nothing, so its live entity looks stale. So does a column whose only
aspect is left out for an invalid value (#364). DataHub's own handler only holds removal back
for a failure on the report, which would fail the run too.
"""

from collections.abc import Callable, Iterable

from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.ingestion.source.state.entity_removal_state import GenericCheckpointState
from datahub.ingestion.source.state.stale_entity_removal_handler import (
    StaleEntityRemovalHandler,
)
from datahub.ingestion.source.state.stateful_ingestion_base import StateProviderWrapper

from datahub_yaml_source.yaml_source_config import YamlSourceConfig
from datahub_yaml_source.yaml_source_report import YamlSourceReport


class YamlStaleEntityRemovalHandler(StaleEntityRemovalHandler):
    """Keeps every entity of the previous run when a document failed to parse or build.
    All of them, since a document that doesn't parse may not say which entity it declares.
    They stay in the saved state, so what is really gone is removed by the next run
    without a failed document.

    Otherwise, keeps only the entities and columns with an aspect left out: they are known."""

    report: YamlSourceReport

    def __init__(
        self,
        state_provider: StateProviderWrapper,
        report: YamlSourceReport,
        config: YamlSourceConfig,
        ctx: PipelineContext,
    ) -> None:
        # No `platform`, as when DataHub creates the handler for this source: it names the
        # saved state, and another name would lose the state of earlier runs.
        super().__init__(
            state_provider=state_provider,
            report=report,
            config=config,
            state_type_class=GenericCheckpointState,
            pipeline_name=ctx.pipeline_name,
            run_id=ctx.run_id,
        )

    def gen_removed_entity_workunits(self) -> Iterable[MetadataWorkUnit]:
        # Called once the whole stream has been read: every failure is known by then.
        if self.report.has_failed_documents:
            if kept := self._keep_previous_entities(lambda _: True):
                self.report.report_entities_kept_from_stale_removal(kept)
        else:  # No warning: the problem that left them out names them.
            self._keep_previous_entities(self.report.left_out.__contains__)
        yield from super().gen_removed_entity_workunits()

    def _keep_previous_entities(self, is_kept: Callable[[str], bool]) -> int:
        """Returns how many were kept."""
        if not self.is_checkpointing_enabled():
            return 0
        previous = self.state_provider.get_last_checkpoint(self.job_id, self.state_type_class)
        current = self.state_provider.get_current_checkpoint(self.job_id)
        if previous is None or current is None:
            return 0
        kept = list(filter(is_kept, previous.state.get_urns_not_in("*", current.state)))
        for urn in kept:
            current.state.add_checkpoint_urn("", urn)
        return len(kept)
