from collections.abc import Iterable

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import DisplayPropertiesClass
from datahub.metadata.urns import GlossaryTermUrn
from datahub.sdk.glossary_node import GlossaryNode
from datahub.sdk.glossary_term import GlossaryTerm

from datahub_yaml_source.builders.common import CommonAspect, common_sdk_kwargs
from datahub_yaml_source.models import GlossaryNodeDoc, GlossaryRelatedTermsDoc, GlossaryTermDoc
from datahub_yaml_source.references import References
from datahub_yaml_source.urns import ReferenceIndex
from datahub_yaml_source.yaml_source_report import YamlSourceReport

# Neither SDK V2 wrapper implements HasSubtype (verified via __mro__ against
# acryl-datahub 1.7.0.3); GlossaryNode additionally has no HasDomain.
# GlossaryNodeDoc's domain/subTypes and GlossaryTermDoc's subTypes therefore
# route through `common_sdk_kwargs()`'s extra_aspects fallback automatically.
# (Both wrappers gained a native `tags=` kwarg in the 1.7.x SDK -- they didn't
# have one in 1.6.0.13, where this connector's floor previously sat.)
_GLOSSARY_NODE_NATIVE_KWARGS: frozenset[CommonAspect] = frozenset({"owners", "links", "tags"})
_GLOSSARY_TERM_NATIVE_KWARGS: frozenset[CommonAspect] = frozenset(
    {"owners", "links", "tags", "domain"}
)


def _resolve_related_term_urns(
    term_ids: list[str] | None, refs: References, relation: str
) -> list[str | GlossaryTermUrn] | None:
    # Returns URN strings; the `str | GlossaryTermUrn` element type just matches
    # `GlossaryTerm`'s constructor params (a `list[str]` won't assign to them).
    if not term_ids:
        return None
    return [
        refs.glossary_term(term_id, field=f"glossaryRelatedTerms.{relation}")
        for term_id in term_ids
    ]


def build_glossary_node(
    doc: GlossaryNodeDoc, index: ReferenceIndex, report: YamlSourceReport
) -> Iterable[MetadataWorkUnit]:
    context = f"GLOSSARY_NODE '{doc.id}'"
    refs = References(index, report, context)
    parent_node_urn = refs.glossary_node(doc.parentNode) if doc.parentNode else None

    common = common_sdk_kwargs(doc, index, report, context, native=_GLOSSARY_NODE_NATIVE_KWARGS)
    if doc.displayProperties:
        extra_aspects = list(common.get("extra_aspects") or [])
        extra_aspects.append(DisplayPropertiesClass(colorHex=doc.displayProperties.colorHex))
        common["extra_aspects"] = extra_aspects

    node = GlossaryNode(
        id=doc.id,
        display_name=doc.name,
        definition=doc.definition or "",
        parent_node=parent_node_urn,
        **common,
    )
    yield from node.as_workunits()


def build_glossary_term(
    doc: GlossaryTermDoc, index: ReferenceIndex, report: YamlSourceReport
) -> Iterable[MetadataWorkUnit]:
    context = f"GLOSSARY_TERM '{doc.id}'"
    refs = References(index, report, context)
    parent_node_urn = refs.glossary_node(doc.parentNode) if doc.parentNode else None

    common = common_sdk_kwargs(doc, index, report, context, native=_GLOSSARY_TERM_NATIVE_KWARGS)
    if doc.displayProperties:
        extra_aspects = list(common.get("extra_aspects") or [])
        extra_aspects.append(DisplayPropertiesClass(colorHex=doc.displayProperties.colorHex))
        common["extra_aspects"] = extra_aspects

    related: GlossaryRelatedTermsDoc = doc.glossaryRelatedTerms or GlossaryRelatedTermsDoc()

    term = GlossaryTerm(
        id=doc.id,
        display_name=doc.name,
        definition=doc.definition or "",
        parent_node=parent_node_urn,
        term_source=doc.termSource or "INTERNAL",
        source_ref=doc.sourceRef,
        source_url=doc.sourceUrl,
        is_a=_resolve_related_term_urns(related.isRelatedTerms, refs, "isRelatedTerms"),
        has_a=_resolve_related_term_urns(related.hasRelatedTerms, refs, "hasRelatedTerms"),
        values=_resolve_related_term_urns(related.values, refs, "values"),
        related_terms=_resolve_related_term_urns(related.relatedTerms, refs, "relatedTerms"),
        **common,
    )
    yield from term.as_workunits()
