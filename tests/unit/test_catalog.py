"""What the package asks the server about the catalog (issue #324).

Seam: `Catalog`, through both its adapters. `DataHubCatalog` talks to the same
in-memory server, seen through the calls of DataHubGraph.
"""

from collections.abc import Callable

import pytest
from datahub.metadata.schema_classes import (
    DatasetProfileClass,
    DatasetPropertiesClass,
    StatusClass,
    VersionPropertiesClass,
    VersionTagClass,
)
from in_memory_catalog import InMemoryCatalog, InMemoryGraph

from datahub_yaml_source.catalog import Catalog, DataHubCatalog, Expectation

PATIENT = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.patient,PROD)"
ENCOUNTER = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.encounter,PROD)"
VERSION_SET = "urn:li:versionSet:(x,dataset)"

OpenCatalog = Callable[[InMemoryCatalog], Catalog]


def _through_datahub_graph(server: InMemoryCatalog) -> Catalog:
    def sleep(seconds: float) -> None:
        server.now += seconds

    return DataHubCatalog(
        InMemoryGraph(server),  # type: ignore[arg-type] -- only the calls the catalog makes
        clock=lambda: server.now,
        sleep=sleep,
    )


@pytest.fixture(params=["in memory", "DataHubGraph"])
def open_catalog(request: pytest.FixtureRequest) -> OpenCatalog:
    return _through_datahub_graph if request.param == "DataHubGraph" else lambda server: server


def _present(urn: str) -> Expectation:
    return Expectation(urn, StatusClass, lambda status: [] if status else ["aspect missing"])


SHOWN = StatusClass(removed=False)


def test_an_aspect_is_read_or_none(open_catalog: OpenCatalog):
    catalog = open_catalog(InMemoryCatalog({PATIENT: [DatasetPropertiesClass(name="patient")]}))

    read = catalog.read(PATIENT, DatasetPropertiesClass)

    assert read is not None and read.name == "patient"
    assert catalog.read(ENCOUNTER, DatasetPropertiesClass) is None


def test_a_timeseries_aspect_is_read_by_its_latest_value(open_catalog: OpenCatalog):
    profile = DatasetProfileClass(timestampMillis=1, rowCount=3)

    assert open_catalog(InMemoryCatalog({PATIENT: [profile]})).read(
        PATIENT, DatasetProfileClass
    ) == (profile)


def test_a_frozen_version_is_unlinked_from_its_version_set(open_catalog: OpenCatalog):
    properties = VersionPropertiesClass(
        versionSet=VERSION_SET, version=VersionTagClass(versionTag="1.0.0"), sortId="1"
    )
    server = InMemoryCatalog({PATIENT: [properties]})
    catalog = open_catalog(server)

    catalog.unlink_frozen_version(PATIENT, VERSION_SET)

    assert server.unlinked == [(PATIENT, VERSION_SET)]
    assert catalog.read(PATIENT, VersionPropertiesClass) is None


def test_only_what_is_not_confirmed_yet_is_read_again_every_2_s(open_catalog: OpenCatalog):
    server = InMemoryCatalog({PATIENT: [None, None, SHOWN], ENCOUNTER: [SHOWN]})
    confirmed_at: list[float] = []

    outcome = open_catalog(server).read_until_confirmed(
        [_present(PATIENT), _present(ENCOUNTER)],
        timeout=120,
        on_confirmed=lambda: confirmed_at.append(server.now),
    )

    assert server.reads == [PATIENT, ENCOUNTER, PATIENT, PATIENT]
    assert confirmed_at == [0.0, 4.0]
    assert outcome.unconfirmed == {}
    assert outcome.seconds == 4.0
    assert outcome.error is None


def test_on_timeout_the_differences_of_the_last_round_are_given(open_catalog: OpenCatalog):
    server = InMemoryCatalog({PATIENT: [None, DatasetPropertiesClass(name="old")]})
    expected = Expectation(
        PATIENT,
        DatasetPropertiesClass,
        lambda read: ["aspect missing"] if read is None else [f"name: {read.name}"],
    )

    outcome = open_catalog(server).read_until_confirmed([expected], timeout=5)

    # Rounds at 0, 2 and 4 s: one more would end after the timeout.
    assert outcome.unconfirmed == {expected: ["name: old"]}
    assert outcome.seconds == 4.0
    assert outcome.error is None


def test_two_expectations_on_one_aspect_are_confirmed_separately(open_catalog: OpenCatalog):
    met, unmet = _present(PATIENT), Expectation(PATIENT, StatusClass, lambda _: ["never"])

    outcome = open_catalog(InMemoryCatalog({PATIENT: [SHOWN]})).read_until_confirmed(
        [met, unmet], timeout=0
    )

    assert outcome.unconfirmed == {unmet: ["never"]}


def test_a_failed_read_stops_the_reads_and_is_given(open_catalog: OpenCatalog):
    server = InMemoryCatalog(failing={"read"})
    expected = _present(PATIENT)

    outcome = open_catalog(server).read_until_confirmed([expected], timeout=120)

    assert isinstance(outcome.error, ConnectionError)
    assert list(outcome.unconfirmed) == [expected]
    assert outcome.seconds == 0
