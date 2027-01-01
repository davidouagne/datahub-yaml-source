"""The rules on dependencies of ADR-0012: the core knows no server and no run.

PyTestArch reads the imports of the source, the ones under `TYPE_CHECKING` and inside
functions included. It checks direct imports: no chain can leave the core either, since
none of its modules may import anything outside it.
"""

from pathlib import Path

import pytest
from pytestarch import (
    EvaluableArchitecture,
    LayeredArchitecture,
    LayerRule,
    Rule,
    get_evaluable_architecture,
)

PACKAGE = "datahub_yaml_source"

# The place of each module (ADR-0012 §1). A new module must be given one.
LAYERS = {
    "core": [
        "models",
        "input_contract",
        "structured_values",
        "parsed_repository",
        "loading_findings",
        "urns",
        "references",
        "dataset_references",
        "duplicate_entities",
        "duplicate_events",
        "emitted_urns",
        "emitted_aspects",
        "builders",
        "kinds",
        "compiling",
        "yaml_source_report",
    ],
    "run steps": [
        "loader",
        "deferred_aspects",
        "commit_wait",
        "release",
        "read_back",
        "receipt",
        "minimum_server_version",
        "stale_removal",
        "yaml_source_config",
    ],
    # Each port is in the same file as its adapters.
    "ports and driven adapters": [
        "path_entries",
        "catalog",
        "credentials",
        "server_version",
        "delivery",
    ],
    "driving adapter": ["yaml_source", "verify"],
}

FORBIDDEN_ACCESS = [
    ("core", "run steps"),
    ("core", "ports and driven adapters"),
    ("core", "driving adapter"),
    ("ports and driven adapters", "run steps"),
    ("ports and driven adapters", "driving adapter"),
    ("run steps", "driving adapter"),
]

# What reads a file, the network, a server, the run or the clock, and who may import it.
ONLY_IMPORTED_BY = {
    "requests": ["path_entries", "credentials"],
    "yaml": ["loader"],
    "os": ["path_entries"],
    "pathlib": ["path_entries", "yaml_source_config"],
    "time": ["catalog"],
    "subprocess": ["yaml_source_config"],
    "datahub.configuration.git": ["yaml_source_config"],
    "datahub.ingestion.source.aws": ["path_entries"],
    "datahub.ingestion.graph": ["catalog", "credentials", "delivery", "verify"],
    "datahub.ingestion.run": ["delivery", "verify"],
}

# Optional extras, only reached through the two SDK modules above.
NEVER_IMPORTED = ["boto3", "git"]


def _named(modules: list[str]) -> list[str]:
    return [f"{PACKAGE}.{module}" for module in modules]


@pytest.fixture(scope="module")
def source() -> EvaluableArchitecture:
    path = str(Path(__file__).parents[2] / "src" / PACKAGE)
    return get_evaluable_architecture(path, path, exclude_external_libraries=False)


@pytest.fixture(scope="module")
def layers() -> LayeredArchitecture:
    architecture = LayeredArchitecture()
    for name, modules in LAYERS.items():
        architecture = architecture.layer(name).containing_modules(_named(modules))
    return architecture


def test_every_module_has_one_place(source: EvaluableArchitecture):
    modules = [
        m
        for m in source.modules
        if m.startswith(f"{PACKAGE}.") and m.count(".") == 1 and m != f"{PACKAGE}.__init__"
    ]

    assert sorted(modules) == sorted(_named([m for names in LAYERS.values() for m in names]))


@pytest.mark.parametrize(("inner", "outer"), FORBIDDEN_ACCESS)
def test_dependencies_point_inward(
    source: EvaluableArchitecture, layers: LayeredArchitecture, inner: str, outer: str
):
    rule = (
        LayerRule()
        .based_on(layers)
        .layers_that()
        .are_named(inner)
        .should_not()
        .access_layers_that()
        .are_named(outer)
    )
    rule.assert_applies(source)


@pytest.mark.parametrize("library", ONLY_IMPORTED_BY)
def test_the_outside_world_is_reached_from_its_adapters_only(
    source: EvaluableArchitecture, library: str
):
    allowed = _named(ONLY_IMPORTED_BY[library])
    others = [
        m for m in _named([m for names in LAYERS.values() for m in names]) if m not in allowed
    ]
    (
        Rule()
        .modules_that()
        .are_named(library)
        .should_not()
        .be_imported_by_modules_that()
        .are_named(others)
        .assert_applies(source)
    )


def test_the_optional_extras_are_never_imported_directly(source: EvaluableArchitecture):
    assert not [m for m in source.modules if m.split(".")[0] in NEVER_IMPORTED]
