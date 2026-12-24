"""An unusable `path` entry fails the run, and is told the same way by `test_connection`
(#254, #278). One without a YAML file is usable, with a warning (#280).

Seams: `YamlSource.get_workunits` and `YamlSource.test_connection`. Stand-ins sit at the
edges only: the S3 client, the `git` clone, and an HTTP server on the loopback.
"""

import io
import os
import sys
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest
from botocore.exceptions import ClientError
from datahub.configuration.common import ConfigurationError
from datahub.configuration.git import GitInfo
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.source.aws.aws_common import AwsConnectionConfig

from datahub_yaml_source.yaml_source import YamlSource

GIT_INFO = {"repo": "https://github.com/aphp/datahub-sample"}


class _S3Client:
    """The bucket 'readable' holds a tag and an object that can't be read. A bucket not
    named here can't be listed."""

    buckets: ClassVar = {
        "readable": ["locked.yml", "tag.yml"],
        "empty": [],
        "not-yaml": ["meta/notes.txt"],
        "hidden": ["meta/.ci.yml"],
        "placeholder": ["meta/"],  # What the S3 console creates for a folder.
    }

    def _list(self, Bucket: str, Prefix: str) -> dict:
        if Bucket not in self.buckets:
            raise ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "ListObjectsV2"
            )
        keys = [key for key in self.buckets[Bucket] if key.startswith(Prefix)]
        # Like S3, no "Contents" at all when nothing matches.
        return {"Contents": [{"Key": key} for key in keys]} if keys else {"KeyCount": 0}

    def list_objects_v2(self, Bucket: str, Prefix: str, MaxKeys: int) -> dict:
        return self._list(Bucket, Prefix)

    def get_paginator(self, operation_name: str) -> "_S3Client":
        return self

    def paginate(self, Bucket: str, Prefix: str) -> Iterator[dict]:
        yield self._list(Bucket, Prefix)

    def get_object(self, Bucket: str, Key: str) -> dict:
        if Key == "locked.yml":
            raise ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "GetObject"
            )
        return {"Body": io.BytesIO(b"kind: TAG\nname: from_s3\n")}


class _HttpHandler(BaseHTTPRequestHandler):
    """Like some real servers, it refuses HEAD on what it serves."""

    documents: ClassVar = {
        "/tag.yml": b"kind: TAG\nname: from_http\n",
        "/broken.yml": b"kind: [\n",
        "/binary.yml": b"\xff\xfe\xff",
    }

    def do_GET(self) -> None:
        body = self.documents.get(self.path)
        self.send_response(404 if body is None else 200)
        self.end_headers()
        self.wfile.write(body or b"")

    def do_HEAD(self) -> None:
        self.send_response(405 if self.path in self.documents else 404)
        self.end_headers()

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def http_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _HttpHandler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def _s3(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(AwsConnectionConfig, "get_s3_client", lambda self: _S3Client())


@pytest.fixture
def usable(tmp_path: Path) -> str:
    directory = tmp_path / "usable"
    directory.mkdir()
    (directory / "tag.yml").write_text("kind: TAG\nname: usable\n")
    return str(directory)


def _missing(tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    return str(tmp_path / "missing"), "does not exist"


def _file(tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    (tmp_path / "file.yml").write_text("kind: TAG\nname: x\n")
    return str(tmp_path / "file.yml"), "not a directory"


def _unlistable(tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    locked = tmp_path / "locked"
    locked.mkdir()
    real_scandir = os.scandir

    def scandir(path: str | Path | int = ".") -> object:
        # On Linux, `shutil.rmtree` passes a file descriptor, from any clean-up meanwhile.
        if str(path) == str(locked):
            raise PermissionError("permission denied")
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)
    return str(locked), "permission denied"


def _s3_denied(tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    return "s3://denied/prefix", "AccessDenied"


def _s3_typo(tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    return "s3://readable/typo", "no object matches"


def _s3_empty(tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    return "s3://empty", "no object matches"


def _no_s3_extra(tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    # None in `sys.modules` makes the import raise, as it does without boto3.
    monkeypatch.setitem(sys.modules, "datahub.ingestion.source.aws.aws_common", None)
    return "s3://readable/", "pip install datahub-yaml-source[s3]"


def _http_404(tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    return f"{http_url}/missing.yml", "404"


def _http_glob(tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    return f"{http_url}/*.yml", "Glob patterns"


MakeEntry = Callable[[Path, str, pytest.MonkeyPatch], tuple[str, str]]

UNUSABLE: dict[str, MakeEntry] = {
    "missing directory": _missing,
    "file": _file,
    "directory that can't be listed": _unlistable,
    "S3 prefix that can't be listed": _s3_denied,
    "S3 prefix that matches nothing": _s3_typo,
    "empty S3 bucket": _s3_empty,
    "S3 without the extra": _no_s3_extra,
    "HTTP not found": _http_404,
    "HTTP glob": _http_glob,
}


@pytest.fixture(params=UNUSABLE.values(), ids=UNUSABLE.keys())
def unusable(
    request: pytest.FixtureRequest, tmp_path: Path, http_url: str, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, str]:
    """An unusable entry, and what is said of it."""
    entry: tuple[str, str] = request.param(tmp_path, http_url, monkeypatch)
    return entry


def _source(path: list[str], *, strict: bool = False, **config: object) -> YamlSource:
    return YamlSource.create(
        {
            "path": path,
            "aws_connection": None if "git_info" in config else {},
            "check_credentials": False,
            "fail_on_unresolved_reference": strict,
            **config,
        },
        PipelineContext(run_id="t"),
    )


def _urns(source: YamlSource) -> set[str]:
    return {wu.get_urn() for wu in source.get_workunits()}


def _empty_entries(source: YamlSource) -> list[str]:
    """The entries named by the only warning there may be, "No YAML files found"."""
    warnings = list(source.report.warnings)
    assert [w.title for w in warnings] in ([], ["No YAML files found"])
    return [entry for w in warnings for entry in w.context]


def _assert_capable(entry: str) -> None:
    report = YamlSource.test_connection(
        {"path": entry, "aws_connection": {}, "check_credentials": False}
    )
    assert report.basic_connectivity.capable


def _assert_strict_run_fails(source: YamlSource, entry: str, cause: str) -> None:
    emitted = []
    with pytest.raises(ConfigurationError) as raised:
        for wu in source.get_workunits():
            emitted.append(wu)
    assert entry in str(raised.value)
    assert cause in str(raised.value)
    assert emitted == []


def _assert_one_failure(source: YamlSource, entry: str, cause: str) -> None:
    (failure,) = source.report.failures
    (context,) = failure.context
    assert entry in context
    assert cause in context
    assert not source.report.warnings
    assert not source.report.document_problems


def test_an_unusable_entry_is_one_failure_and_the_others_are_emitted(
    unusable: tuple[str, str], usable: str
):
    source = _source([unusable[0], usable])

    assert _urns(source) == {"urn:li:tag:usable"}
    _assert_one_failure(source, *unusable)


def test_an_unusable_entry_fails_a_strict_run_with_nothing_emitted(
    unusable: tuple[str, str], usable: str
):
    _assert_strict_run_fails(_source([usable, unusable[0]], strict=True), *unusable)


def test_test_connection_tells_the_same_of_an_unusable_entry(
    unusable: tuple[str, str], usable: str
):
    entry, cause = unusable

    report = YamlSource.test_connection(
        {"path": [usable, entry], "aws_connection": {}, "check_credentials": False}
    )

    assert not report.basic_connectivity.capable
    assert report.basic_connectivity.failure_reason.startswith(f"{entry}: ")
    assert cause in report.basic_connectivity.failure_reason


@pytest.mark.parametrize("name", ["missing", "file.yml"])
@pytest.mark.parametrize("mode", ["run", "strict run", "test_connection"])
def test_an_entry_unusable_in_the_git_checkout(
    tmp_path: Path, usable: str, monkeypatch: pytest.MonkeyPatch, name: str, mode: str
):
    (tmp_path / "file.yml").write_text("kind: TAG\nname: x\n")
    monkeypatch.setattr(GitInfo, "clone", lambda self, **_: tmp_path)
    cause = "does not exist" if name == "missing" else "not a directory"
    path = ["usable", name]

    if mode == "run":
        source = _source(path, git_info=GIT_INFO)
        assert _urns(source) == {"urn:li:tag:usable"}
        _assert_one_failure(source, name, cause)
    elif mode == "strict run":
        _assert_strict_run_fails(_source(path, strict=True, git_info=GIT_INFO), name, cause)
    else:
        report = YamlSource.test_connection(
            {"path": path, "git_info": GIT_INFO, "check_credentials": False}
        )
        assert not report.basic_connectivity.capable
        assert name in report.basic_connectivity.failure_reason
        assert cause in report.basic_connectivity.failure_reason


@pytest.mark.parametrize("bucket", ["not-yaml", "hidden", "placeholder"])
def test_an_s3_prefix_that_matches_any_object_is_usable(bucket: str, usable: str):
    entry = f"s3://{bucket}/meta/"
    source = _source([entry, usable])

    assert _urns(source) == {"urn:li:tag:usable"}
    assert not source.report.failures
    assert _empty_entries(source) == [entry]
    _assert_capable(entry)


def test_an_unreadable_s3_object_is_a_warning_and_the_others_are_emitted():
    source = _source(["s3://readable/"])

    assert _urns(source) == {"urn:li:tag:from_s3"}
    assert not source.report.failures
    (warning,) = source.report.warnings
    assert "s3://readable/locked.yml" in str(warning.context)


def test_an_unreadable_local_file_is_a_warning_and_the_others_are_emitted(usable: str):
    (Path(usable) / "binary.yml").write_bytes(b"\xff\xfe\xff")
    source = _source([usable])

    assert _urns(source) == {"urn:li:tag:usable"}
    assert not source.report.failures
    (warning,) = source.report.warnings
    assert "binary.yml" in str(warning.context)


def test_a_run_reads_from_an_http_server_that_refuses_head(http_url: str):
    source = _source([f"{http_url}/tag.yml"])

    assert _urns(source) == {"urn:li:tag:from_http"}
    assert not source.report.failures


@pytest.mark.parametrize(
    ("name", "config"),
    [("broken.yml", {}), ("binary.yml", {}), ("tag.yml", {"max_input_file_bytes": 5})],
)
def test_a_fetched_document_that_cannot_be_translated_is_a_warning(
    http_url: str, usable: str, name: str, config: dict
):
    source = _source([f"{http_url}/{name}", usable], **config)
    if config:  # The cap applies to both entries.
        assert _urns(source) == set()
    else:
        assert _urns(source) == {"urn:li:tag:usable"}

    assert not source.report.failures
    assert source.report.documents_failed_to_parse == (2 if config else 1)


@pytest.fixture
def empty(tmp_path: Path) -> str:
    """A directory without any YAML file."""
    directory = tmp_path / "empty"
    directory.mkdir()
    (directory / "readme.md").write_text("no metadata here")
    return str(directory)


@pytest.mark.parametrize("strict", [False, True], ids=["not strict", "strict"])
def test_an_entry_without_yaml_files_is_a_warning_and_the_others_are_emitted(
    empty: str, usable: str, strict: bool
):
    source = _source([empty, usable], strict=strict)

    assert _urns(source) == {"urn:li:tag:usable"}
    assert _empty_entries(source) == [empty]
    assert not source.report.failures
    assert not source.report.document_problems
    _assert_capable(empty)


def test_an_entry_with_only_hidden_files_is_a_warning_besides_the_info(empty: str, usable: str):
    (Path(empty) / ".ci.yml").write_text("stages: [test]\n")
    source = _source([empty, usable])

    assert _urns(source) == {"urn:li:tag:usable"}
    assert _empty_entries(source) == [empty]
    assert "Hidden files skipped" in [i.title for i in source.report.infos]


def test_every_entry_without_yaml_files_is_named(empty: str, usable: str):
    source = _source([empty, usable, "s3://not-yaml/meta/"])

    assert _urns(source) == {"urn:li:tag:usable"}
    assert _empty_entries(source) == [empty, "s3://not-yaml/meta/"]


def test_an_entry_whose_files_were_read_through_another_is_not_empty(usable: str):
    source = _source([usable, usable])

    assert _urns(source) == {"urn:li:tag:usable"}
    assert _empty_entries(source) == []


def test_an_entry_whose_only_file_cannot_be_read_is_not_empty(empty: str, usable: str):
    (Path(empty) / "binary.yml").write_bytes(b"\xff\xfe\xff")
    source = _source([empty, usable])

    assert _urns(source) == {"urn:li:tag:usable"}
    assert [w.title for w in source.report.warnings] == ["Failed to parse YAML document"]


def test_an_empty_entry_of_a_git_checkout_is_named_as_written(
    tmp_path: Path, empty: str, usable: str, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(GitInfo, "clone", lambda self, **_: tmp_path)
    source = _source(["empty", "usable"], git_info=GIT_INFO)

    assert _urns(source) == {"urn:li:tag:usable"}
    assert _empty_entries(source) == ["empty"]
