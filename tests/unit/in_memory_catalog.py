"""The in-memory server shared by the tests of everything that reads the catalog back."""

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from datahub.metadata.schema_classes import _Aspect

from datahub_yaml_source.catalog import Catalog


class InMemoryCatalog(Catalog):
    """A server showing, for each URN, one answer per read; the last one repeats.

    An answer of another type than the one read counts as no aspect. A list is several
    timeseries events. Its clock only
    moves when the catalog waits between two rounds.
    """

    def __init__(
        self,
        answers: Mapping[str, Sequence[_Aspect | list[_Aspect] | None]] | None = None,
        *,
        failing: Collection[str] = (),
        log: list[str] | None = None,
    ) -> None:
        super().__init__(clock=lambda: self.now, sleep=self._advance)
        self.now = 0.0
        self.reads: list[str] = []
        self.unlinked: list[tuple[str, str]] = []  # (frozen version, version set)
        self._answers = dict(answers or {})
        self._failing = failing  # "read", "unlink"
        self._log = log if log is not None else []

    def _advance(self, seconds: float) -> None:
        self.now += seconds

    def read(self, urn: str, aspect_type: type[_Aspect], timestamp: int | None = None) -> Any:
        if "read" in self._failing:
            raise ConnectionError("server down")
        answers = self._answers.get(urn, [None])
        answer = answers[min(self.reads.count(urn), len(answers) - 1)]
        self.reads.append(urn)
        self._log.append(f"read {urn}")
        found = [
            a
            for a in (answer if isinstance(answer, list) else [answer])
            if isinstance(a, aspect_type)
            and (timestamp is None or getattr(a, "timestampMillis", None) == timestamp)
        ]
        return found[0] if found else None

    def unlink_frozen_version(self, frozen_version: str, version_set: str) -> None:
        if "unlink" in self._failing:
            raise ValueError("Unexpected response: {}")
        self.unlinked.append((frozen_version, version_set))
        # As the server does: the unlink removes its versionProperties at once.
        del self._answers[frozen_version]


class InMemoryGraph:
    """An InMemoryCatalog seen through the calls of DataHubGraph, for whole runs."""

    server_config = None  # no version to check

    def __init__(self, catalog: InMemoryCatalog) -> None:
        self._catalog = catalog

    def get_config(self) -> dict:
        return {}

    def get_aspect(self, entity_urn: str, aspect_type: type[_Aspect]) -> Any:
        # The real server has no versioned value of a timeseries aspect.
        assert aspect_type.ASPECT_TYPE != "timeseries"
        return self._catalog.read(entity_urn, aspect_type)

    def get_latest_timeseries_value(
        self, entity_urn: str, aspect_type: type[_Aspect], filter_criteria_map: dict[str, str]
    ) -> Any:
        assert aspect_type.ASPECT_TYPE == "timeseries"
        assert filter_criteria_map.keys() <= {"timestampMillis"}
        timestamp = filter_criteria_map.get("timestampMillis")
        return self._catalog.read(
            entity_urn, aspect_type, None if timestamp is None else int(timestamp)
        )

    def execute_graphql(self, query: str, variables: dict) -> dict:
        assert "unlinkAssetVersion(input: $input)" in query
        unlink = variables["input"]
        self._catalog.unlink_frozen_version(unlink["unlinkedEntity"], unlink["versionSet"])
        return {"unlinkAssetVersion": {"urn": unlink["versionSet"]}}
