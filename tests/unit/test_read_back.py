"""What a server kept of the aspects it was sent (ADR-0007 §3, ADR-0010; issues #143, #204).

Seams in read_back.py: `containment_diffs(sent, read_back)` and
`patch_diffs(ops, read_back)` (the comparison), and `read_back` (waits until
the server shows what was sent, or times out).
"""

from typing import Any

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.metadata.schema_classes import DatasetPropertiesClass, StatusClass

from datahub_yaml_source.read_back import containment_diffs, patch_diffs, read_back


def test_identical_aspects_have_no_difference():
    sent = {"name": "patient", "tags": [{"tag": "urn:li:tag:pii"}]}

    assert containment_diffs(sent, {"name": "patient", "tags": [{"tag": "urn:li:tag:pii"}]}) == []


def test_values_the_server_adds_are_allowed():
    sent = {"name": "patient", "customProperties": {"a": "1"}}
    read_back = {
        "name": "patient",
        "customProperties": {"a": "1", "b": "2"},
        "created": {"time": 1},
    }

    assert containment_diffs(sent, read_back) == []


def test_a_trimmed_field_is_reported_with_its_path():
    sent = {"name": "patient", "owners": [{"owner": "urn:li:corpuser:a", "attribution": "x"}]}
    read_back = {"name": "patient", "owners": [{"owner": "urn:li:corpuser:a"}]}

    assert containment_diffs(sent, read_back) == ["/owners/0: no matching element"]


def test_a_changed_value_is_reported_with_both_sides():
    assert containment_diffs({"a": {"b": 1}}, {"a": {"b": 2}}) == ["/a/b: sent 1, read back 2"]


def test_list_elements_are_matched_in_any_order():
    sent = {"fields": [{"path": "a"}, {"path": "b"}]}
    read_back = {"fields": [{"path": "b", "type": "x"}, {"path": "a"}]}

    assert containment_diffs(sent, read_back) == []


def test_a_missing_aspect_is_reported():
    assert containment_diffs({"a": 1}, None) == ["aspect missing"]


def test_a_patch_add_is_checked_against_the_resulting_state():
    ops = [{"op": "add", "path": "/lastModified", "value": {"time": 5}}]

    assert patch_diffs(ops, {"name": "x", "lastModified": {"time": 5}}) == []
    assert patch_diffs(ops, {"name": "x"}) == ["/lastModified: missing"]


def test_a_patch_path_keyed_by_urn_is_found_in_the_stored_array():
    # Patch builders key array elements by URN; the stored aspect is a list.
    ops = [
        {"op": "add", "path": "/tags/urn:li:tag:pii", "value": {"tag": "urn:li:tag:pii"}},
    ]

    assert patch_diffs(ops, {"tags": [{"tag": "urn:li:tag:pii"}]}) == []
    assert patch_diffs(ops, {"tags": [{"tag": "urn:li:tag:phi"}]}) == [
        "/tags/urn:li:tag:pii: missing"
    ]


def test_a_patch_path_with_json_pointer_escapes_is_decoded():
    ops = [{"op": "add", "path": "/customProperties/a~1b~0c", "value": "x"}]

    assert patch_diffs(ops, {"customProperties": {"a/b~c": "x"}}) == []


PATIENT = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.patient,PROD)"
ENCOUNTER = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.encounter,PROD)"
PATIENT_PROPERTIES = MetadataChangeProposalWrapper(
    entityUrn=PATIENT, aspect=DatasetPropertiesClass(name="patient")
)
ENCOUNTER_STATUS = MetadataChangeProposalWrapper(
    entityUrn=ENCOUNTER, aspect=StatusClass(removed=False)
)


class _Server:
    """Stands in for DataHubGraph: each aspect visible from a given read on."""

    def __init__(self, visible_from: dict[str, int], sent: list[MetadataChangeProposalWrapper]):
        self.visible_from = visible_from  # URN -> number of the first read that sees it
        self.aspects = {mcp.entityUrn: mcp.aspect for mcp in sent}
        self.reads: list[str] = []

    def get_aspect(self, urn: str, aspect_type: type) -> Any:
        self.reads.append(urn)
        if self.reads.count(urn) < self.visible_from.get(urn, 1):
            return None
        return self.aspects[urn]


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _read_back(server: _Server, sent: list, clock: _Clock, timeout: float = 120) -> list[str]:
    return read_back(server, sent, timeout=timeout, clock=clock, sleep=clock.sleep)


def test_an_aspect_not_yet_visible_is_read_again_until_it_is():
    sent = [PATIENT_PROPERTIES]
    server = _Server({PATIENT: 3}, sent)
    clock = _Clock()

    assert _read_back(server, sent, clock) == []
    assert server.reads == [PATIENT, PATIENT, PATIENT]
    assert clock.now == 4.0


def test_a_confirmed_aspect_is_not_read_again():
    sent = [PATIENT_PROPERTIES, ENCOUNTER_STATUS]
    server = _Server({ENCOUNTER: 2}, sent)
    clock = _Clock()

    assert _read_back(server, sent, clock) == []
    assert server.reads == [ENCOUNTER, PATIENT, ENCOUNTER]


def test_on_timeout_the_differences_of_the_last_round_are_reported():
    sent = [PATIENT_PROPERTIES, ENCOUNTER_STATUS]
    server = _Server({PATIENT: 1000}, sent)
    clock = _Clock()

    diffs = _read_back(server, sent, clock, timeout=10)

    assert diffs == [f"{PATIENT} datasetProperties: aspect missing"]
    assert clock.now <= 10
