"""What a server kept of the aspects it was sent (ADR-0007 §3, ADR-0010; issues #143, #204).

Seams in read_back.py: `containment_diffs(sent, read_back)` and
`patch_diffs(ops, read_back)` (the comparison), and `read_back` (waits until
the server shows what was sent, or times out).
"""

import pytest
from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.metadata.schema_classes import DatasetPropertiesClass, StatusClass
from datahub.specific.dataset import DatasetPatchBuilder
from in_memory_catalog import InMemoryCatalog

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

    assert containment_diffs(sent, read_back) == ["/owners/0/attribution: missing"]


def test_an_element_that_is_not_there_is_reported_as_such():
    sent = {"fields": [{"fieldPath": "a", "type": "x"}, {"fieldPath": "b", "type": "x"}]}
    read_back = {"fields": [{"fieldPath": "a", "type": "x"}]}

    assert containment_diffs(sent, read_back) == ["/fields/1: no matching element"]


def test_another_column_type_is_a_difference():
    # A union is an object whose only key is the name of the type, often with an empty value.
    sent = {"fields": [{"fieldPath": "a", "type": {"type": {"StringType": {}}}}]}
    read_back = {"fields": [{"fieldPath": "a", "type": {"type": {"NumberType": {}}}}]}

    assert containment_diffs(sent, read_back) == ["/fields/0/type/type/StringType: missing"]


def test_an_empty_list_that_the_server_leaves_out_is_no_difference():
    assert containment_diffs({"name": "x", "tags": []}, {"name": "x"}) == []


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


def test_an_aspect_not_yet_visible_is_read_again_until_it_is():
    server = InMemoryCatalog({PATIENT: [None, None, PATIENT_PROPERTIES.aspect]})

    assert read_back(server, [PATIENT_PROPERTIES]) == []
    assert server.reads == [PATIENT, PATIENT, PATIENT]
    assert server.now == 4.0


def test_a_confirmed_aspect_is_not_read_again():
    sent = [PATIENT_PROPERTIES, ENCOUNTER_STATUS]
    server = InMemoryCatalog(
        {PATIENT: [PATIENT_PROPERTIES.aspect], ENCOUNTER: [None, ENCOUNTER_STATUS.aspect]}
    )

    assert read_back(server, sent) == []
    assert server.reads == [ENCOUNTER, PATIENT, ENCOUNTER]


def test_on_timeout_the_differences_of_the_last_round_are_reported():
    sent = [PATIENT_PROPERTIES, ENCOUNTER_STATUS]
    server = InMemoryCatalog({ENCOUNTER: [ENCOUNTER_STATUS.aspect]})

    diffs = read_back(server, sent, timeout=10)

    assert diffs == [f"{PATIENT} datasetProperties: aspect missing"]
    assert server.now <= 10


def test_a_failed_read_is_raised():
    # The Version check must not take it for a difference, still less for a success.
    with pytest.raises(ConnectionError, match="server down"):
        read_back(InMemoryCatalog(failing={"read"}), [PATIENT_PROPERTIES])


def test_a_patch_is_read_back_by_the_state_it_produces(capsys: pytest.CaptureFixture[str]):
    patches = DatasetPatchBuilder(PATIENT).add_custom_property("owner", "dpi").build()
    kept = DatasetPropertiesClass(name="patient", customProperties={"owner": "dpi"})
    lost = DatasetPropertiesClass(name="patient")

    assert read_back(InMemoryCatalog({PATIENT: [kept]}), patches) == []
    assert read_back(InMemoryCatalog({PATIENT: [lost]}), patches, timeout=0) == [
        f"{PATIENT} datasetProperties (PATCH): /customProperties/owner: missing"
    ]
    assert capsys.readouterr().out == "Read back 1 aspects and patches.\n" * 2
