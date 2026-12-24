"""S3 and HTTP(S) path entries: listing, reads, and size enforcement.

Hand-rolled stand-ins rather than moto or a real HTTP server: they cover the few client
methods used here (`get_paginator()`/`get_object()` of the S3 client; `requests.get()`,
returning something with `.raise_for_status()`/`.headers`/`.iter_content()`). The S3 one
replaces what DataHub's `AwsConnectionConfig.get_s3_client` returns.
"""

import io

import pytest
import requests
from datahub.ingestion.source.aws.aws_common import AwsConnectionConfig

from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.path_entries import (
    HttpPathEntry,
    LocalPathEntry,
    S3PathEntry,
    UnusablePathEntryError,
)

# --- S3 fakes -------------------------------------------------------------


class _FakePaginator:
    def __init__(self, keys, page_size=2):
        self._keys = keys
        self._page_size = page_size

    def paginate(self, Bucket, Prefix):
        matching = [k for k in self._keys if k.startswith(Prefix)]
        for i in range(0, len(matching), self._page_size):
            yield {"Contents": [{"Key": k} for k in matching[i : i + self._page_size]]}


class _FakeS3Client:
    def __init__(self, keys, bodies=None):
        self._keys = keys
        self._bodies = bodies or {}

    def get_paginator(self, operation_name):
        assert operation_name == "list_objects_v2"
        return _FakePaginator(self._keys)

    def get_object(self, Bucket, Key):
        body = self._bodies[Key]
        return {"Body": io.BytesIO(body), "ContentLength": len(body)}


@pytest.fixture
def s3(monkeypatch):
    """Put these keys, and bodies, in every bucket."""

    def _s3(keys, bodies=None):
        client = _FakeS3Client(keys, bodies)
        monkeypatch.setattr(AwsConnectionConfig, "get_s3_client", lambda self: client)

    return _s3


# --- HTTP fakes -------------------------------------------------------------


class _FakeHttpResponse:
    def __init__(self, content: bytes, headers=None, ok=True):
        self._content = content
        self.headers = headers or {}
        self._ok = ok

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def raise_for_status(self):
        if not self._ok:
            raise requests.HTTPError("simulated HTTP failure")

    def iter_content(self, chunk_size):
        data = self._content
        for i in range(0, len(data), chunk_size):
            yield data[i : i + chunk_size]


# --- list_files: s3:// ---------------------------------------------


def test_s3_entry_lists_prefix_recursively_across_pages(s3):
    s3(
        keys=[
            "layer1/a.yml",
            "layer1/nested/b.yaml",
            "layer2/c.yml",
            "layer1/ignore.txt",
        ]
    )

    found = S3PathEntry("s3://bucket/layer1", {}).list_files().files

    assert found == ["s3://bucket/layer1/a.yml", "s3://bucket/layer1/nested/b.yaml"]


def test_s3_entry_extension_match_is_case_insensitive(s3):
    s3(keys=["a.YML", "b.Yaml", "c.txt"])

    found = S3PathEntry("s3://bucket/", {}).list_files().files

    assert found == ["s3://bucket/a.YML", "s3://bucket/b.Yaml"]


@pytest.mark.parametrize(
    ("prefix", "expected"),
    [
        ("", ["meta/a.yml", "meta/sub/b.yml"]),
        ("meta/", ["meta/a.yml", "meta/sub/b.yml"]),
        # A prefix isn't always a directory: here the rest of the key is "/a.yml", then ".yml".
        ("meta", ["meta/a.yml", "meta/sub/b.yml"]),
        ("meta/a", ["meta/a.yml"]),
        ("meta/.github/", ["meta/.github/c.yml"]),
        ("meta/.git", ["meta/.github/c.yml"]),
    ],
)
def test_s3_entry_skips_hidden_segments_after_the_prefix(prefix, expected, s3):
    s3(keys=["meta/a.yml", "meta/sub/b.yml", "meta/.github/c.yml", ".ci.yml"])

    found = S3PathEntry(f"s3://bucket/{prefix}", {}).list_files().files

    assert found == [f"s3://bucket/{key}" for key in expected]


def test_s3_entry_requires_aws_connection():
    with pytest.raises(UnusablePathEntryError, match="aws_connection"):
        S3PathEntry("s3://bucket/prefix").list_files()


# --- list_files: http(s):// ----------------------------------------


def test_http_entry_returns_single_url_unchanged():
    found = HttpPathEntry("https://example.com/catalog.yml").list_files().files

    assert found == ["https://example.com/catalog.yml"]


def test_http_entry_reads_a_hidden_file_name():
    url = "https://example.com/.meta/.catalog.yml"

    assert HttpPathEntry(url).list_files().files == [url]


def test_http_entry_rejects_glob_pattern():
    with pytest.raises(UnusablePathEntryError, match="Glob patterns"):
        HttpPathEntry("https://example.com/*.yml").list_files()


# --- load_repository: s3:// --------------------------------------------------


def test_load_repository_reads_s3_object(s3):
    body = b"kind: TAG\nname: from_s3\n"
    s3(keys=["assets.yml"], bodies={"assets.yml": body})

    repo = load_repository(
        [S3PathEntry("s3://bucket/", {})],
        on_error=lambda path, msg: (_ for _ in ()).throw(AssertionError(msg)),
    )

    assert len(repo.tags) == 1
    assert repo.tags[0].name == "from_s3"


def test_load_repository_enforces_max_input_file_bytes_for_s3(s3):
    body = b"kind: TAG\nname: too_big\n"
    s3(keys=["assets.yml"], bodies={"assets.yml": body})

    errors = []
    repo = load_repository(
        [S3PathEntry("s3://bucket/", {})],
        on_error=lambda path, msg: errors.append((path, msg)),
        max_input_file_bytes=5,
    )

    assert len(errors) == 1
    assert "max_input_file_bytes" in errors[0][1]
    assert len(repo.tags) == 0


# --- load_repository: http(s):// --------------------------------------------


def test_load_repository_reads_http_url(monkeypatch):
    body = b"kind: TAG\nname: from_http\n"

    def fake_get(url, timeout, stream, **kwargs):
        assert url == "https://example.com/catalog.yml"
        return _FakeHttpResponse(body, headers={"Content-Length": str(len(body))})

    monkeypatch.setattr(requests, "get", fake_get)

    repo = load_repository(
        [HttpPathEntry("https://example.com/catalog.yml")],
        on_error=lambda path, msg: (_ for _ in ()).throw(AssertionError(msg)),
    )

    assert len(repo.tags) == 1
    assert repo.tags[0].name == "from_http"


def test_load_repository_reports_http_error_status(monkeypatch):
    def fake_get(url, timeout, stream, **kwargs):
        return _FakeHttpResponse(b"", ok=False)

    monkeypatch.setattr(requests, "get", fake_get)

    unusable = []
    load_repository(
        [HttpPathEntry("https://example.com/missing.yml")],
        on_error=lambda path, msg: pytest.fail(msg),
        on_unusable_entry=lambda entry, cause: unusable.append((entry, cause)),
    )

    [(entry, cause)] = unusable
    assert entry == "https://example.com/missing.yml"
    assert "simulated HTTP failure" in cause


def test_load_repository_raises_on_an_unusable_entry_without_a_callback():
    with pytest.raises(UnusablePathEntryError, match="Glob patterns"):
        load_repository(
            [HttpPathEntry("https://example.com/*.yml")], on_error=lambda path, msg: None
        )


def test_load_repository_enforces_max_input_file_bytes_for_http_via_content_length(monkeypatch):
    body = b"kind: TAG\nname: too_big\n"

    def fake_get(url, timeout, stream, **kwargs):
        return _FakeHttpResponse(body, headers={"Content-Length": str(len(body))})

    monkeypatch.setattr(requests, "get", fake_get)

    errors = []
    load_repository(
        [HttpPathEntry("https://example.com/catalog.yml")],
        on_error=lambda path, msg: errors.append((path, msg)),
        max_input_file_bytes=5,
    )

    assert len(errors) == 1
    assert "max_input_file_bytes" in errors[0][1]


def test_load_repository_enforces_max_input_file_bytes_for_http_via_streaming_cap(monkeypatch):
    # No Content-Length header -- the cap must still be enforced while streaming.
    body = b"kind: TAG\nname: too_big\n"

    def fake_get(url, timeout, stream, **kwargs):
        return _FakeHttpResponse(body, headers={})

    monkeypatch.setattr(requests, "get", fake_get)

    errors = []
    load_repository(
        [HttpPathEntry("https://example.com/catalog.yml")],
        on_error=lambda path, msg: errors.append((path, msg)),
        max_input_file_bytes=5,
    )

    assert len(errors) == 1
    assert "max_input_file_bytes" in errors[0][1]


# --- load_repository: mixed entries -------------------------------------------


def test_load_repository_combines_local_s3_and_http_entries(tmp_path, monkeypatch, s3):
    (tmp_path / "local.yml").write_text("kind: TAG\nname: from_local\n")

    s3(keys=["s3asset.yml"], bodies={"s3asset.yml": b"kind: TAG\nname: from_s3\n"})

    def fake_get(url, timeout, stream, **kwargs):
        return _FakeHttpResponse(b"kind: TAG\nname: from_http\n")

    monkeypatch.setattr(requests, "get", fake_get)

    repo = load_repository(
        [
            LocalPathEntry(str(tmp_path)),
            S3PathEntry("s3://bucket/", {}),
            HttpPathEntry("https://example.com/extra.yml"),
        ],
        on_error=lambda path, msg: (_ for _ in ()).throw(AssertionError(msg)),
    )

    assert {t.name for t in repo.tags} == {"from_local", "from_s3", "from_http"}
