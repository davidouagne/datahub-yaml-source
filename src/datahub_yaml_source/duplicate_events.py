"""Timeseries events that the server can't tell apart: it keeps only the last one.

Several events of one entity are normal, each at its own time. Compared once compiled, and
not as documents: an event may come from a raw aspect or from a DATA_PROCESS_INSTANCE, and a
field left out counts as its default.
"""

from collections import Counter
from collections.abc import Iterable
from typing import Any, NamedTuple

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.api.workunit import MetadataWorkUnit

from datahub_yaml_source.yaml_source_report import YamlSourceReport

_WHOLE_TABLE = "FULL_TABLE_SNAPSHOT"  # The partition of an event that names none.


class _EventIdentity(NamedTuple):
    """All that tells two events apart, as observed on DataHub 1.7 and 1.10 (#347). Neither the
    type of the partition nor any other field does, such as the `runId` of an assertion."""

    urn: str | None
    aspect_name: str | None
    timestamp_millis: int
    partition: str
    message_id: str | None
    granularity: tuple[int, str] | None

    @classmethod
    def of(cls, event: MetadataChangeProposalWrapper) -> "_EventIdentity":
        aspect: Any = event.aspect
        partition, granularity = aspect.partitionSpec, aspect.eventGranularity
        return cls(
            urn=event.entityUrn,
            aspect_name=event.aspectName,
            timestamp_millis=aspect.timestampMillis,
            partition=_WHOLE_TABLE if partition is None else partition.partition,
            message_id=aspect.messageId,
            granularity=(granularity.multiple, granularity.unit) if granularity else None,
        )

    def __str__(self) -> str:
        details = [f"timestampMillis {self.timestamp_millis}"]
        if self.partition != _WHOLE_TABLE:
            details.append(f"partition '{self.partition}'")
        if self.message_id is not None:
            details.append(f"messageId '{self.message_id}'")
        if self.granularity is not None:
            multiple, unit = self.granularity
            details.append(f"eventGranularity {multiple} {unit}")
        return f"{self.aspect_name} events of {self.urn} at {', '.join(details)}"


class DuplicateEventCheck:
    """Counts the events emitted, and reports those that the server can't tell apart."""

    def __init__(self, report: YamlSourceReport) -> None:
        self._report = report
        self._events: Counter[_EventIdentity] = Counter()

    def record(self, workunits: Iterable[MetadataWorkUnit]) -> None:
        for wu in workunits:
            metadata = wu.metadata
            if not isinstance(metadata, MetadataChangeProposalWrapper):
                continue
            if metadata.aspect is not None and metadata.aspect.ASPECT_TYPE == "timeseries":
                self._events[_EventIdentity.of(metadata)] += 1

    def report_duplicates(self) -> None:
        for identity, count in self._events.items():
            if count > 1:
                self._report.report_duplicate_event(f"{count} {identity}")
