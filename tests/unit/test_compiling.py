"""Compiling needs no run (#322). Seam: `compile_documents`."""

import ast
from pathlib import Path

import datahub_yaml_source
from datahub_yaml_source.compiling import compile_documents
from datahub_yaml_source.models import DomainDoc, TagDoc
from datahub_yaml_source.parsed_repository import ParsedRepository
from datahub_yaml_source.yaml_source_report import YamlSourceReport


def test_documents_compile_without_a_source_or_a_pipeline():
    repository = ParsedRepository(
        domains=[
            DomainDoc(kind="DOMAIN", id="child", name="Child", parentDomain="parent"),
            DomainDoc(kind="DOMAIN", id="parent", name="Parent"),
        ],
        tags=[TagDoc(kind="TAG", name="pii")],
    )
    report = YamlSourceReport()

    urns = [wu.get_urn() for wu in compile_documents(repository, None, report)]

    assert list(dict.fromkeys(urns)) == [
        "urn:li:tag:pii",
        "urn:li:domain:parent",
        "urn:li:domain:child",
    ]
    assert report.document_problems == []


PACKAGE = Path(datahub_yaml_source.__file__).parent


def _imports(module: str) -> set[str]:
    """The dotted names `module` imports, the ones for type checking included."""
    source = PACKAGE.parent.joinpath(*module.split(".")).with_suffix(".py")
    names: set[str] = set()
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{module}: this test can't follow a relative import"
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _all_imports(module: str) -> set[str]:
    """What `module` imports, directly or through other modules of this package."""
    modules = {
        ".".join(path.relative_to(PACKAGE.parent).with_suffix("").parts)
        for path in PACKAGE.rglob("*.py")
        if path.name != "__init__.py"
    }
    found: set[str] = set()
    visited: set[str] = set()
    pending = {module}
    while pending:
        current = pending.pop()
        visited.add(current)
        names = _imports(current)
        found |= names
        # `from package.module import name`, or `from package import module`.
        pending |= {m for m in modules for n in names if n == m or n.startswith(f"{m}.")} - visited
    return found


def test_compiling_imports_nothing_that_needs_a_run_or_a_server():
    # What the code imports, not what Python loads: the package's `__init__` always loads
    # `YamlSource`, for DataHub to find it.
    names = _all_imports("datahub_yaml_source.compiling")

    assert "datahub_yaml_source.urns.ReferenceIndex" in names
    run_modules = (
        "yaml_source",
        "delivery",
        "deferred_aspects",
        "commit_wait",
        "release",
        "credentials",
        "server_version",
    )
    forbidden = [f"datahub_yaml_source.{name}" for name in run_modules]
    forbidden += ["datahub.ingestion.graph", "datahub.ingestion.run"]
    assert not {n for n in names for f in forbidden if n == f or n.startswith(f"{f}.")}
    forbidden_names = {"YamlSource", "PipelineContext", "DataHubGraph"}
    assert not {n for n in names if n.rpartition(".")[2] in forbidden_names}


def test_the_delivery_of_a_run_is_known_without_the_documents():
    # `deferred_aspects` is what puts the two together (#323).
    names = _all_imports("datahub_yaml_source.delivery")

    assert not {name for name in names if name.startswith("datahub_yaml_source")}
