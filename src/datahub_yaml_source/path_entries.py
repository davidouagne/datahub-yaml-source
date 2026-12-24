"""One entry of the source's `path`: a local directory, an S3 prefix, or the URL of a
single file.

`path_entry()` is the only place that decides which one a value is. Config validation, a
run and `test_connection` all go through the entries it returns, so they can't disagree
about one.

boto3 stays optional. `datahub.ingestion.source.aws.aws_common` imports it at module
level, as does `datahub.ingestion.source.common.object_store_files`, so importing either
here would force the 's3' extra on every recipe, local-only ones included. Only
`S3PathEntry` needs it, and imports it when it first talks to S3. HTTP reads are
hand-rolled with `requests`, a base dependency of acryl-datahub, for the same reason.
"""

import contextlib
import functools
import os
import re
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import urlparse

import requests
from datahub.ingestion.source.aws.s3_util import is_s3_uri
from datahub.ingestion.source.common.http_connection_config import HTTPConnectionConfig

if TYPE_CHECKING:
    # At runtime this would import boto3 (see the module docstring).
    from datahub.ingestion.source.aws.aws_common import AwsConnectionConfig

_YAML_SUFFIXES = (".yml", ".yaml")
_HTTP_URI_PATTERN = re.compile(r"^https?://", re.IGNORECASE)
_GLOB_CHARACTERS = frozenset("*?[]")
_HTTP_TIMEOUT_SECONDS = 30
_HTTP_CHECK_TIMEOUT_SECONDS = 10
_HTTP_CHUNK_BYTES = 1024 * 1024


class UnusablePathEntryError(Exception):
    """The entry is missing, isn't a directory, or can't be listed or fetched. The message
    is the cause, without the entry."""


class FileSizeExceededError(ValueError):
    """A file exceeded the configured `max_input_file_bytes` cap."""

    def __init__(self, uri: str, max_bytes: int, size: int | None = None) -> None:
        problem = "exceeds" if size is None else f"is {size} bytes, over"
        super().__init__(
            f"{uri} {problem} the configured max_input_file_bytes limit of {max_bytes}"
        )


class FileListing(NamedTuple):
    """The files of an entry, as paths or URIs, sorted."""

    files: list[str]
    hidden: list[str]  # Left out of the scan.


class PathEntry(ABC):
    """An entry of `path`. Creating one opens nothing."""

    def __init__(self, location: str) -> None:
        self.location = location  # As the user wrote it: how a problem names the entry.

    def __str__(self) -> str:
        return self.location

    @abstractmethod
    def check(self) -> None:
        """Raise `UnusablePathEntryError` if the entry can't be used, as cheaply as
        possible and without reading any file."""

    @abstractmethod
    def list_files(self) -> FileListing:
        """List the YAML files, or raise `UnusablePathEntryError`.

        Hidden files, and files in a hidden directory below the entry, are listed apart.
        The entry itself is never tested: naming a hidden directory is how to have it read.
        """

    @abstractmethod
    def read(self, uri: str, max_bytes: int | None) -> bytes:
        """Read one of the listed files. Raises `FileSizeExceededError` over `max_bytes`,
        `UnusablePathEntryError` if that makes the whole entry unusable, and anything else
        if only this file can't be read."""

    def file_identity(self, uri: str) -> str:
        """The same string for one file, however the entry leading to it is written."""
        return uri


class LocalPathEntry(PathEntry):
    """A directory, scanned recursively. A relative one is relative to `base_dir`."""

    def __init__(self, location: str, base_dir: Path | None = None) -> None:
        super().__init__(location)
        self._directory = Path(location) if base_dir is None else base_dir / location

    def check(self) -> None:
        try:
            if not self._directory.exists():
                raise UnusablePathEntryError("does not exist")
            if not self._directory.is_dir():
                raise UnusablePathEntryError("is not a directory")
            # `Path.rglob` finds nothing in a directory it can't list, and says nothing.
            with os.scandir(self._directory):
                pass
        except OSError as e:
            raise UnusablePathEntryError(f"could not be listed: {e}") from e

    def list_files(self) -> FileListing:
        self.check()
        paths = {p for suffix in _YAML_SUFFIXES for p in self._directory.rglob(f"*{suffix}")}
        hidden = {p for p in paths if _is_hidden(p.relative_to(self._directory).parts)}
        return FileListing(
            files=sorted(str(p) for p in paths - hidden), hidden=sorted(str(p) for p in hidden)
        )

    def read(self, uri: str, max_bytes: int | None) -> bytes:
        path = Path(uri)
        if max_bytes is not None and (size := path.stat().st_size) > max_bytes:
            raise FileSizeExceededError(uri, max_bytes, size)
        return path.read_bytes()

    def file_identity(self, uri: str) -> str:
        return os.path.normcase(os.path.realpath(uri))


@contextlib.contextmanager
def _s3_listing() -> Iterator[None]:
    """Any error while listing makes the entry unusable."""
    try:
        yield
    except UnusablePathEntryError:
        raise
    except Exception as e:
        raise UnusablePathEntryError(f"could not be listed: {e}") from e


class S3PathEntry(PathEntry):
    """An 's3://bucket/prefix', listed recursively.

    S3 has no directories: it answers for a prefix that matches nothing, such as a typo,
    with an empty listing. That is what a missing directory looks like here, so the entry
    is unusable. Any object makes it usable, even one that isn't read.
    """

    _NO_OBJECT = "no object matches this prefix"

    def __init__(self, location: str, aws_connection: dict[str, Any] | None = None) -> None:
        super().__init__(location)
        self._connection_config = aws_connection
        parsed = urlparse(location)
        self._bucket = parsed.netloc
        self._prefix = parsed.path.lstrip("/")

    @functools.cached_property
    def _connection(self) -> "AwsConnectionConfig":
        if self._connection_config is None:
            raise UnusablePathEntryError("'aws_connection' is required to read an S3 path")
        try:
            from datahub.ingestion.source.aws.aws_common import (  # noqa: PLC0415  # imports boto3
                AwsConnectionConfig,
            )
        except ImportError as e:
            raise UnusablePathEntryError(
                "Reading s3:// paths requires the 's3' extra: pip install datahub-yaml-source[s3]"
            ) from e
        return AwsConnectionConfig.model_validate(self._connection_config)

    def check(self) -> None:
        with _s3_listing():
            page = self._connection.get_s3_client().list_objects_v2(
                Bucket=self._bucket, Prefix=self._prefix, MaxKeys=1
            )
        if not page.get("Contents"):
            raise UnusablePathEntryError(self._NO_OBJECT)

    def list_files(self) -> FileListing:
        """Lists by prefix (paginated `list_objects_v2`) rather than using DataHub's
        `expand_object_store_glob()` helper: that helper only matches a fixed number of
        '/'-separated segments, so a '**' pattern can't traverse an arbitrarily deep
        directory tree the way a prefix listing -- or `Path.rglob` -- can.
        """
        matches_any = False
        keys: list[str] = []
        with _s3_listing():
            paginator = self._connection.get_s3_client().get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=self._prefix):
                for obj in page.get("Contents", []):
                    matches_any = True
                    if obj["Key"].lower().endswith(_YAML_SUFFIXES):
                        keys.append(obj["Key"])
        if not matches_any:
            raise UnusablePathEntryError(self._NO_OBJECT)

        # A prefix may end within a segment ("meta" for "meta/a.yml"). The user chose that
        # segment, hidden or not, so only the ones that start after the prefix are tested.
        partial = 1 if self._prefix and not self._prefix.endswith("/") else 0
        hidden = {key for key in keys if _is_hidden(key[len(self._prefix) :].split("/")[partial:])}
        return FileListing(
            files=sorted(f"s3://{self._bucket}/{key}" for key in keys if key not in hidden),
            hidden=sorted(f"s3://{self._bucket}/{key}" for key in hidden),
        )

    def read(self, uri: str, max_bytes: int | None) -> bytes:
        parsed = urlparse(uri)
        response = self._connection.get_s3_client().get_object(
            Bucket=parsed.netloc, Key=parsed.path.lstrip("/")
        )
        body = response["Body"]
        if max_bytes is None:
            content: bytes = body.read()
            return content
        declared_size = response.get("ContentLength")
        if declared_size is not None and declared_size > max_bytes:
            raise FileSizeExceededError(uri, max_bytes, declared_size)
        # Read at most max_bytes+1 so an oversized object trips the cap without
        # pulling the whole body into memory (a lying/absent ContentLength above).
        data: bytes = body.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise FileSizeExceededError(uri, max_bytes)
        return data


class HttpPathEntry(PathEntry):
    """The 'http(s)://' URL of a single YAML file: HTTP has no directory listing. The file
    is the whole entry, so failing to fetch it makes the entry unusable."""

    def __init__(self, location: str, http_connection: HTTPConnectionConfig | None = None) -> None:
        super().__init__(location)
        self._http_connection = http_connection

    def _request_kwargs(self) -> dict[str, Any]:
        return self._http_connection.to_request_kwargs() if self._http_connection else {}

    def check(self) -> None:
        self.list_files()
        try:
            requests.head(
                self.location,
                timeout=_HTTP_CHECK_TIMEOUT_SECONDS,
                allow_redirects=True,
                **self._request_kwargs(),
            ).raise_for_status()
        except Exception as e:
            raise UnusablePathEntryError(f"could not be reached: {e}") from e

    def list_files(self) -> FileListing:
        """The URL itself. Sends nothing: some servers refuse the `HEAD` of `check()`, and
        a run fetches the URL anyway."""
        if any(c in _GLOB_CHARACTERS for c in self.location):
            raise UnusablePathEntryError(
                "Glob patterns are not supported for http(s):// URIs. "
                "Provide the URL of a single YAML file instead."
            )
        return FileListing(files=[self.location], hidden=[])

    def read(self, uri: str, max_bytes: int | None) -> bytes:
        try:
            return self._fetch(uri, max_bytes)
        except FileSizeExceededError:
            raise
        except Exception as e:
            raise UnusablePathEntryError(f"could not be fetched: {e}") from e

    def _fetch(self, uri: str, max_bytes: int | None) -> bytes:
        with requests.get(
            uri, timeout=_HTTP_TIMEOUT_SECONDS, stream=True, **self._request_kwargs()
        ) as resp:
            resp.raise_for_status()
            declared = resp.headers.get("Content-Length", "")
            if max_bytes is not None and declared.isdigit() and int(declared) > max_bytes:
                raise FileSizeExceededError(uri, max_bytes, int(declared))
            buffer = bytearray()
            for chunk in resp.iter_content(chunk_size=_HTTP_CHUNK_BYTES):
                buffer.extend(chunk)
                if max_bytes is not None and len(buffer) > max_bytes:
                    raise FileSizeExceededError(uri, max_bytes)
            return bytes(buffer)


def path_entry(
    location: str,
    *,
    base_dir: Path | None = None,
    aws_connection: dict[str, Any] | None = None,
    http_connection: HTTPConnectionConfig | None = None,
) -> PathEntry:
    """The entry that `location`, a value of `path`, stands for."""
    if is_s3_uri(location):
        return S3PathEntry(location, aws_connection)
    if _HTTP_URI_PATTERN.match(location):
        return HttpPathEntry(location, http_connection)
    return LocalPathEntry(location, base_dir)


def _is_hidden(segments: Iterable[str]) -> bool:
    """Whether a path below a scanned entry has a hidden file or directory in it, such
    as `.github/`: tooling configuration, not metadata."""
    return any(segment.startswith(".") for segment in segments)
