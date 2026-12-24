"""A preview writes, a dry run doesn't (#255). Seam: real pipeline runs with a `file` sink."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.run.pipeline import Pipeline, PipelineInitError

PREVIEW_WORKUNITS = 4


@pytest.fixture
def output(tmp_path: Path) -> Path:
    return tmp_path / "output.json"


@pytest.fixture
def run(tmp_path: Path, output: Path):
    """Ingest a tree of three datasets; return the records the sink wrote."""
    tree = tmp_path / "tree"
    tree.mkdir()
    for name in "abc":
        (tree / f"{name}.yml").write_text(f"kind: DATASET\nname: {name}\nplatform: postgres\n")

    def _run(config: dict[str, Any] | None = None, **modes: bool) -> list[dict[str, Any]]:
        output.unlink(missing_ok=True)
        pipeline = Pipeline.create(
            {
                "source": {"type": "yaml", "config": {"path": str(tree), **(config or {})}},
                "sink": {"type": "file", "config": {"filename": os.path.relpath(output)}},
            },
            preview_workunits=PREVIEW_WORKUNITS,
            **modes,
        )
        pipeline.run()
        pipeline.raise_from_status()
        return json.loads(output.read_text(encoding="utf-8")) if output.exists() else []

    return _run


def test_a_preview_writes_its_first_work_units(run):
    everything = run()

    assert len(everything) > PREVIEW_WORKUNITS
    assert len(run(preview_mode=True)) == PREVIEW_WORKUNITS
    assert run(dry_run=True) == []
    assert run(dry_run=True, preview_mode=True) == []


def test_a_release_run_is_refused_in_preview(run, output: Path):
    with pytest.raises(PipelineInitError, match="--dry-run") as error:
        run({"release_version": "1.0.0"}, preview_mode=True)

    assert isinstance(error.value.__cause__, ConfigurationError)
    # The sink creates its file before the source starts.
    assert json.loads(output.read_text(encoding="utf-8")) == []


def test_a_release_run_is_accepted_in_a_dry_run_preview(run):
    assert run({"release_version": "1.0.0"}, dry_run=True, preview_mode=True) == []
