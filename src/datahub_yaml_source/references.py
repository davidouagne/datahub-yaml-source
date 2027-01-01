"""Turns the references a builder reads into URNs or ContainerKeys, in one place."""

from collections.abc import Callable, Mapping
from typing import Any

from datahub.emitter.mcp_builder import ContainerKey

from datahub_yaml_source.models import ContainerRef
from datahub_yaml_source.structured_values import is_left_out
from datahub_yaml_source.urns import (
    ReferenceIndex,
    application_urn,
    container_key,
    domain_urn,
    glossary_node_urn,
    glossary_term_urn,
    structured_property_urn,
    tag_urn,
)
from datahub_yaml_source.yaml_source_report import YamlSourceReport


class References:
    """Resolves the references of one document, or of one part of it (`context`).

    Each method returns the target's identity whether or not the tree declares it, and
    reports it when it doesn't. `field` is what the message calls the reference.
    Dataset references are checked in `dataset_references.py`.
    """

    def __init__(self, index: ReferenceIndex, report: YamlSourceReport, context: str) -> None:
        self._index = index
        self._report = report
        self._context = context

    def tag(self, name: str) -> str:
        return self._resolve(name, self._index.has_tag, tag_urn, "tag")

    def glossary_term(self, term_id: str, *, field: str = "glossaryTerm") -> str:
        return self._resolve(term_id, self._index.has_glossary_term, glossary_term_urn, field)

    def glossary_node(self, node_id: str) -> str:
        return self._resolve(
            node_id, self._index.has_glossary_node, glossary_node_urn, "parentNode"
        )

    def domain(self, domain_id: str, *, field: str = "domain") -> str:
        return self._resolve(domain_id, self._index.has_domain, domain_urn, field)

    def application(self, app_id: str) -> str:
        return self._resolve(app_id, self._index.has_application, application_urn, "application")

    def structured_property(self, qualified_name: str) -> str:
        return self._resolve(
            qualified_name,
            self._index.has_structured_property,
            structured_property_urn,
            "structuredProperty",
        )

    def leaves_out(self, properties: Mapping[str, Any]) -> bool:
        """Whether these `structuredProperties` have a value that the tree doesn't allow, which
        loading has reported: none of them is emitted."""
        return is_left_out(properties, self._index.structured_property_rule)

    def container(self, ref: ContainerRef, *, field: str = "container") -> ContainerKey:
        if not self._index.has_container(ref):
            self._report.report_dangling_reference(
                f"{self._context} references an undeclared {field} "
                f"(platform={ref.platform}, database={ref.database}, schema={ref.schema_name})"
            )
        return container_key(ref)

    def _resolve(
        self,
        reference: str,
        is_declared: Callable[[str], bool],
        build_urn: Callable[[str], str],
        field: str,
    ) -> str:
        # Reported first: `build_urn` raises on a malformed reference.
        if not is_declared(reference):
            self._report.report_dangling_reference(
                f"{self._context} references undeclared {field} '{reference}'"
            )
        return build_urn(reference)
