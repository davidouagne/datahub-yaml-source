import shutil
from pathlib import Path

import pytest
from datahub.configuration.git import GitInfo
from datahub.testing.pytest_hooks import load_golden_flags, pytest_addoption

__all__ = ["load_golden_flags", "pytest_addoption"]


class CloneStandIn:
    """Stands in for `GitInfo.clone`: copies a local directory where the clone would go."""

    def __init__(self, repository: Path) -> None:
        self.repository = repository  # What the remote holds.
        self.error: Exception | None = None  # Raised instead of cloning, if set.
        self.checkouts: list[Path] = []  # One per clone, in order.

    def __call__(self, tmp_path: str) -> Path:
        checkout = Path(tmp_path) / "checkout"
        self.checkouts.append(checkout)
        if self.error is not None:
            raise self.error
        shutil.copytree(self.repository, checkout)
        return checkout


@pytest.fixture
def clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CloneStandIn:
    repository = tmp_path / "repository"
    repository.mkdir()
    stand_in = CloneStandIn(repository)
    monkeypatch.setattr(GitInfo, "clone", lambda self, tmp_path, **_: stand_in(tmp_path))
    return stand_in
