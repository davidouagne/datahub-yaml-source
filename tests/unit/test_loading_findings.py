"""Loading records everything it finds in one place (#325). Seam: `load_repository`."""

from pathlib import Path

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.loading_findings import (
    DuplicateKey,
    EmptyEntry,
    FileScanned,
    HiddenFilesSkipped,
    LoadingFinding,
    ParseFailure,
    UnknownFields,
    UnusableEntry,
)
from datahub_yaml_source.path_entries import LocalPathEntry


def test_every_kind_of_finding_goes_to_the_same_place_in_the_order_found(tmp_path: Path):
    tree, empty, missing = tmp_path / "tree", tmp_path / "empty", tmp_path / "missing"
    tree.mkdir()
    empty.mkdir()
    (tree / ".hidden.yml").write_text("kind: TAG\nname: hidden\n")
    (tree / "a.yml").write_text("kind: TAG\nname: a\nname: b\nz: 1\ny: 2\n")
    (tree / "b.yml").write_text("- not a mapping\n")
    findings: list[LoadingFinding] = []

    repository = load_repository(
        [LocalPathEntry(str(path)) for path in (missing, empty, tree)], findings.append
    )

    a, b = str(tree / "a.yml"), str(tree / "b.yml")
    assert findings == [
        UnusableEntry(str(missing), "does not exist"),
        EmptyEntry(str(empty)),
        FileScanned(a),
        DuplicateKey(a, "name", line=3, first_line=2),
        UnknownFields(a, "kind=TAG", ("y", "z")),
        FileScanned(b),
        ParseFailure(b, "Invalid document: Expected a YAML mapping document, got <class 'list'>"),
        HiddenFilesSkipped((str(tree / ".hidden.yml"),)),
    ]
    assert [tag.name for tag in repository.tags] == ["b"]
