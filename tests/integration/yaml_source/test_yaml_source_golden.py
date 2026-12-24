import os
from pathlib import Path
from typing import Any

import pytest
from datahub.ingestion.run.pipeline import Pipeline
from datahub.testing import mce_helpers
from golden_files import check_golden_file

RESOURCES_DIR = Path(__file__).parent / "resources"
GOLDEN_FILE = Path(__file__).parent / "yaml_source_mces_golden.json"
# Same fixture, as a release run (issue #206): frozen versions and versionProperties.
RELEASE_GOLDEN_FILE = Path(__file__).parent / "yaml_source_release_mces_golden.json"
RELEASE_CONFIG = {"release_version": "1.0.0", "current_version_label": "courante"}


def _relpath(path: Path) -> str:
    # The DataHub file sink/source derive their filesystem implementation from
    # `urlparse(path).scheme`, which misreads a Windows drive letter (`C:\...`)
    # as a URL scheme. Relative paths sidestep that entirely.
    return os.path.relpath(str(path), start=os.getcwd())


def _run_yaml_source_to_file(output_path: Path, extra_config: dict[str, Any]) -> None:
    pipeline = Pipeline.create(
        {
            "run_id": "yaml-source-golden-test",
            "source": {
                "type": "yaml",
                "config": {"path": _relpath(RESOURCES_DIR), **extra_config},
            },
            "sink": {
                "type": "file",
                "config": {"filename": _relpath(output_path)},
            },
        }
    )
    pipeline.run()
    pipeline.raise_from_status()


@pytest.mark.parametrize(
    ("extra_config", "golden_file"),
    [({}, GOLDEN_FILE), (RELEASE_CONFIG, RELEASE_GOLDEN_FILE)],
    ids=["normal-run", "release-run"],
)
def test_yaml_source_produces_expected_golden_file(
    pytestconfig, tmp_path, extra_config: dict[str, Any], golden_file: Path
):
    output_path = tmp_path / "yaml_source_mces.json"
    _run_yaml_source_to_file(output_path, extra_config)

    # The SDK's helper doesn't work on native Windows (see `golden_files`). CI runs on
    # Linux, so it always uses the SDK's helper.
    if os.name == "nt":
        update = pytestconfig.getoption("--update-golden-files")
        check_golden_file(output_path, golden_file, update=update)
    else:
        mce_helpers.check_golden_file(
            pytestconfig,
            output_path=output_path,
            golden_path=golden_file,
        )


def test_yaml_source_reports_no_dangling_references_or_parse_failures():
    """The curated fixture is deliberately self-consistent: every tag, domain,
    glossary term, and container referenced by another document is declared
    somewhere in the tree. This guards against fixture bit-rot."""
    pipeline = Pipeline.create(
        {
            "source": {
                "type": "yaml",
                "config": {"path": _relpath(RESOURCES_DIR)},
            },
            "sink": {"type": "console"},
        }
    )
    pipeline.run()
    pipeline.raise_from_status()

    source_report = pipeline.source.get_report()
    assert source_report.documents_failed_to_parse == 0
    assert len(source_report.dangling_references) == 0
    assert len(source_report.unknown_fields) == 0
    assert len(source_report.unknown_columns) == 0
    assert source_report.datasets_scanned == 6
    assert source_report.containers_scanned == 4
    assert source_report.applications_scanned == 1
    assert source_report.charts_scanned == 1
    assert source_report.dashboards_scanned == 1
    assert source_report.queries_scanned == 1
    assert source_report.incidents_scanned == 1
    assert source_report.documents_scanned == 1
    assert source_report.ml_feature_tables_scanned == 1
    assert source_report.ml_features_scanned == 1
    assert source_report.ml_primary_keys_scanned == 1
    assert source_report.ml_model_groups_scanned == 1
    assert source_report.ml_models_scanned == 1
    assert source_report.semantic_models_scanned == 1
    assert source_report.metrics_scanned == 1
    assert source_report.repositories_scanned == 1
    assert source_report.apis_scanned == 1
    assert source_report.agent_skills_scanned == 1
    assert source_report.ai_agents_scanned == 1
    assert source_report.services_scanned == 1
    assert source_report.data_process_instances_scanned == 2
    assert source_report.assertions_scanned == 3
    assert source_report.raw_aspects_scanned == 5
