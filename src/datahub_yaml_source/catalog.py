"""What this package asks the server about the catalog, once a run writes to it.

Read an aspect, read again until what was sent shows, unlink a frozen version: nothing
else (ADR-0008, ADR-0009, ADR-0010). The start-up checks ask about the token and the
server's version, not the catalog: they are in `credentials` and `server_version`.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Generic

from datahub.emitter.mce_builder import Aspect

if TYPE_CHECKING:
    from datahub.ingestion.graph.client import DataHubGraph

# Seconds between two rounds of reads: fixed, not configurable (ADR-0009).
ROUND_INTERVAL = 2.0

# The SDK's unlink_asset_from_version_set reads versionProperties again first: the
# caller already has them, so this sends the same mutation with their version set.
_UNLINK_VERSION_MUTATION = """
mutation($input: UnlinkVersionInput!) {
    unlinkAssetVersion(input: $input) {
        urn
    }
}
"""


@dataclass(frozen=True, eq=False)
class Expectation(Generic[Aspect]):
    """What the server must show of one aspect."""

    urn: str
    aspect_type: type[Aspect]
    differences: Callable[[Aspect | None], list[str]]
    """What the aspect read (None: there is none) lacks; empty when it is confirmed."""
    timestamp: int | None = None
    """Of a timeseries aspect: the time of the event to read, instead of the latest one."""


@dataclass(frozen=True)
class ReadOutcome:
    """How reading until confirmed ended."""

    unconfirmed: dict[Expectation[Any], list[str]]
    """What wasn't confirmed, in the order given, with the differences last found."""
    seconds: float
    error: Exception | None
    """What stopped it before the timeout, if anything did: normally a failed read."""


class Catalog(ABC):
    """The catalog of one server."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep

    @abstractmethod
    def read(
        self, urn: str, aspect_type: type[Aspect], timestamp: int | None = None
    ) -> Aspect | None:
        """The aspect as the server shows it now; None when there is none. For a timeseries
        one, its latest event, or an event of `timestamp`."""

    @abstractmethod
    def unlink_frozen_version(self, frozen_version: str, version_set: str) -> None:
        """Take a frozen version out of its version set, which removes its
        `versionProperties` at once."""

    def read_until_confirmed(
        self,
        expectations: Iterable[Expectation[Any]],
        timeout: float,
        on_confirmed: Callable[[], None] = lambda: None,
    ) -> ReadOutcome:
        """Read what each expectation is about, and again every `ROUND_INTERVAL` seconds
        what isn't confirmed yet, until all are or `timeout` seconds run out.

        Calls `on_confirmed` at each confirmation. An exception, normally a failed read,
        stops it: it is given in the outcome, not raised.
        """
        unconfirmed: dict[Expectation[Any], list[str]] = {e: [] for e in expectations}
        error: Exception | None = None
        start = self._clock()
        try:
            while unconfirmed:
                for expected in list(unconfirmed):
                    differences = expected.differences(
                        self.read(expected.urn, expected.aspect_type, expected.timestamp)
                    )
                    if differences:
                        unconfirmed[expected] = differences
                    else:
                        del unconfirmed[expected]
                        on_confirmed()
                if not unconfirmed or self._clock() - start + ROUND_INTERVAL > timeout:
                    break
                self._sleep(ROUND_INTERVAL)
        except Exception as e:
            error = e
        return ReadOutcome(unconfirmed, self._clock() - start, error)


class DataHubCatalog(Catalog):
    """The catalog of a live DataHub server."""

    def __init__(
        self,
        graph: DataHubGraph,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(clock=clock, sleep=sleep)
        self._graph = graph

    def read(
        self, urn: str, aspect_type: type[Aspect], timestamp: int | None = None
    ) -> Aspect | None:
        if aspect_type.ASPECT_TYPE == "timeseries":
            return self._graph.get_latest_timeseries_value(
                entity_urn=urn,
                aspect_type=aspect_type,
                filter_criteria_map=(
                    {} if timestamp is None else {"timestampMillis": str(timestamp)}
                ),
            )
        return self._graph.get_aspect(urn, aspect_type)

    def unlink_frozen_version(self, frozen_version: str, version_set: str) -> None:
        self._graph.execute_graphql(
            _UNLINK_VERSION_MUTATION,
            variables={"input": {"versionSet": version_set, "unlinkedEntity": frozen_version}},
        )
