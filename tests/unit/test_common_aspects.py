"""What `common_sdk_kwargs` and `common_aspect_mcps` make of the nine cross-cutting aspects (#251).

The golden test ignores the order of aspects, so it is checked here, for each output.
"""

import pytest
from datahub.metadata.schema_classes import (
    ApplicationsClass,
    DeprecationClass,
    DomainsClass,
    GlobalTagsClass,
    GlossaryTermsClass,
    InstitutionalMemoryClass,
    OwnershipClass,
    StructuredPropertiesClass,
    SubTypesClass,
)

from datahub_yaml_source.builders.common import common_aspect_mcps, common_sdk_kwargs
from datahub_yaml_source.models import DatasetDoc, TagDoc
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.urns import ReferenceIndex
from datahub_yaml_source.yaml_source_report import YamlSourceReport

URN = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.patient,PROD)"

ALL_NINE = {
    "owners": [{"owner": "jdoe"}],
    "tags": ["pii"],
    "glossaryTerms": ["patient"],
    "domains": "care",
    "links": [{"url": "https://example.com", "description": "Docs"}],
    "subTypes": "Table",
    "applications": ["ehr"],
    "deprecation": {"deprecated": True, "note": "old"},
    "structuredProperties": {"retention": 90},
}

# Every one is undeclared in an empty index, and reported in this order.
UNDECLARED = ["pii", "patient", "care", "ehr", "retention"]


def _doc(**fields: object) -> DatasetDoc:
    return DatasetDoc.model_validate(
        {"kind": "DATASET", "name": "db.patient", "platform": "postgres", **fields}
    )


def _sdk_kwargs(doc: object, **options: object) -> tuple[dict, YamlSourceReport]:
    report = YamlSourceReport()
    return common_sdk_kwargs(
        doc, ReferenceIndex(ParsedRepository()), report, "DATASET 'x'", **options
    ), report


def _mcp_aspects(doc: object, **options: object) -> tuple[list, YamlSourceReport]:
    report = YamlSourceReport()
    index = ReferenceIndex(ParsedRepository())
    workunits = list(common_aspect_mcps(URN, doc, index, report, "DATASET 'x'", **options))
    assert {wu.get_urn() for wu in workunits} <= {URN}
    return [wu.metadata.aspect for wu in workunits], report


def _assert_reported_once_each(report: YamlSourceReport, names: list[str]) -> None:
    problems = report.document_problems
    assert len(problems) == len(names)
    for problem, name in zip(problems, names, strict=True):
        assert name in problem


def test_mcps_keep_their_order():
    aspects, report = _mcp_aspects(_doc(**ALL_NINE))

    assert [type(a) for a in aspects] == [
        OwnershipClass,
        GlobalTagsClass,
        GlossaryTermsClass,
        DomainsClass,
        ApplicationsClass,
        InstitutionalMemoryClass,
        DeprecationClass,
        StructuredPropertiesClass,
        SubTypesClass,
    ]
    _assert_reported_once_each(report, UNDECLARED)


def test_extra_aspects_keep_their_order_when_nothing_is_native():
    kwargs, report = _sdk_kwargs(_doc(**ALL_NINE), native=frozenset())

    assert list(kwargs) == ["extra_aspects"]
    assert [type(a) for a in kwargs["extra_aspects"]] == [
        OwnershipClass,
        GlobalTagsClass,
        GlossaryTermsClass,
        DomainsClass,
        InstitutionalMemoryClass,
        SubTypesClass,
        ApplicationsClass,
        DeprecationClass,
        StructuredPropertiesClass,
    ]
    _assert_reported_once_each(report, UNDECLARED)


def test_both_outputs_hold_the_same_values():
    kwargs, _ = _sdk_kwargs(_doc(**ALL_NINE), native=frozenset())
    aspects, _ = _mcp_aspects(_doc(**ALL_NINE))

    def by_name(items: list) -> dict:
        return {a.get_aspect_name(): a.to_obj() for a in items}

    assert by_name(kwargs["extra_aspects"]) == by_name(aspects)


def test_native_aspects_are_constructor_arguments_and_the_rest_extra_aspects():
    kwargs, report = _sdk_kwargs(_doc(**ALL_NINE))

    extra_aspects = kwargs.pop("extra_aspects")
    (link,) = kwargs.pop("links")
    assert (link.url, link.description) == ("https://example.com", "Docs")
    assert kwargs == {
        "owners": [("urn:li:corpuser:jdoe", "TECHNICAL_OWNER")],
        "tags": ["urn:li:tag:pii"],
        "terms": ["urn:li:glossaryTerm:patient"],
        "domain": "urn:li:domain:care",
        "subtype": "Table",
    }
    assert [type(a) for a in extra_aspects] == [
        ApplicationsClass,
        DeprecationClass,
        StructuredPropertiesClass,
    ]
    _assert_reported_once_each(report, UNDECLARED)


def test_an_aspect_the_sdk_class_does_not_accept_is_an_extra_aspect():
    kwargs, _ = _sdk_kwargs(
        _doc(owners=[{"owner": "jdoe"}], tags=["pii"]), native=frozenset({"owners"})
    )

    assert kwargs["owners"] == [("urn:li:corpuser:jdoe", "TECHNICAL_OWNER")]
    assert "tags" not in kwargs
    (tags,) = kwargs["extra_aspects"]
    assert [t.tag for t in tags.tags] == ["urn:li:tag:pii"]


def test_several_subtypes_are_an_extra_aspect_even_when_native():
    # The SDK's `subtype=` holds one value only.
    kwargs, _ = _sdk_kwargs(_doc(subTypes=["Table", "Partitioned"]))

    assert "subtype" not in kwargs
    (sub_types,) = kwargs["extra_aspects"]
    assert sub_types.typeNames == ["Table", "Partitioned"]


@pytest.mark.parametrize("sub_types", ["Table", ["Table", "Partitioned"]])
def test_mcps_hold_every_subtype(sub_types: object):
    aspects, _ = _mcp_aspects(_doc(subTypes=sub_types))

    (aspect,) = aspects
    assert aspect.typeNames == ([sub_types] if isinstance(sub_types, str) else sub_types)


def test_a_document_that_sets_nothing():
    kwargs, _ = _sdk_kwargs(_doc())

    names = ["owners", "tags", "terms", "domain", "links", "subtype", "extra_aspects"]
    assert kwargs == dict.fromkeys(names)
    assert _mcp_aspects(_doc())[0] == []


def test_an_aspect_the_kind_does_not_allow_is_not_an_argument():
    kwargs, _ = _sdk_kwargs(TagDoc(kind="TAG", name="pii"))

    assert kwargs == {"owners": None, "extra_aspects": None}


def test_a_skipped_aspect_is_neither_emitted_nor_reported():
    skip = frozenset({"owners", "subTypes", "domain"})

    aspects, report = _mcp_aspects(_doc(**ALL_NINE), skip=skip)

    assert [type(a) for a in aspects] == [
        GlobalTagsClass,
        GlossaryTermsClass,
        ApplicationsClass,
        InstitutionalMemoryClass,
        DeprecationClass,
        StructuredPropertiesClass,
    ]
    _assert_reported_once_each(report, ["pii", "patient", "ehr", "retention"])
