"""Out-of-range server behaviour (ADR-0007 §2, §4; issue #141).

Seam: constructing `YamlSource` with a `PipelineContext` whose graph is a
double exposing a real `RestServiceConfig` built from a `/config` payload.
The supported range is declared in `server_version.py`, apart from the client requirement.
"""

import logging
from pathlib import Path
from typing import Any

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.utilities.server_config_util import RestServiceConfig
from packaging.version import Version

from datahub_yaml_source.server_version import ServerMinor, supported_range
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig


class _FakeGraph:
    """Stands in for DataHubGraph: only the server config is read."""

    def __init__(self, version: str | None, server_env: str = "core") -> None:
        raw: dict[str, Any] = {"datahub": {"serverEnv": server_env}}
        if version is not None:
            raw["versions"] = {"acryldata/datahub": {"version": version}}
        self.server_config = RestServiceConfig(raw_config=raw)


def _source(tmp_path: Path, graph: _FakeGraph | None, **config_kwargs: Any) -> YamlSource:
    ctx = PipelineContext(run_id="test-run")
    ctx.graph = graph  # type: ignore[assignment]
    # The fake graph only answers the version; the credentials check is
    # covered in test_credentials_check.py.
    config_kwargs.setdefault("check_credentials", False)
    return YamlSource(YamlSourceConfig(path=str(tmp_path), **config_kwargs), ctx)


def _warning_texts(source: YamlSource) -> list[str]:
    return [str(w) for w in source.report.warnings]


def _first_minor_above_range() -> ServerMinor:
    """The minor named by the range's `<X.Y` cap: the first one not verified yet.

    Read from the declared range so that widening the range (ADR-0007
    §7) moves these examples with it instead of turning them red.
    """
    (cap,) = [s for s in supported_range() if s.operator == "<"]
    version = Version(cap.version)
    assert version.minor >= 1, f"cap {cap} leaves no highest supported minor below it"
    return version.major, version.minor


def _server(minor: ServerMinor) -> str:
    """The version string a GMS on the first patch of `minor` reports."""
    return f"v{minor[0]}.{minor[1]}.0"


def test_server_on_the_minor_above_the_range_is_reported_as_out_of_range(tmp_path: Path):
    server = _server(_first_minor_above_range())
    source = _source(tmp_path, _FakeGraph(server))

    warnings = _warning_texts(source)
    assert len(warnings) == 1
    assert server in warnings[0]
    assert str(supported_range()) in warnings[0]


def test_server_on_the_highest_supported_minor_is_in_range(tmp_path: Path):
    major, minor = _first_minor_above_range()
    source = _source(tmp_path, _FakeGraph(_server((major, minor - 1))))

    assert _warning_texts(source) == []


@pytest.mark.parametrize("server", ["v1.7.0", "v1.7.0.1", "v1.8.0", "v1.9.0", "v1.10.0", "v1.10.3"])
def test_every_supported_server_minor_is_in_range(tmp_path: Path, server: str):
    # Whatever client version is required (issue #257): the target is the server.
    source = _source(tmp_path, _FakeGraph(server), strict_version=True)

    assert _warning_texts(source) == []


@pytest.mark.parametrize("server", ["v1.6.0", "v1.6.0.13", "v1.11.0"])
def test_a_server_next_to_the_range_is_out_of_it(tmp_path: Path, server: str):
    (warning,) = _warning_texts(_source(tmp_path, _FakeGraph(server)))
    assert "not supported" in warning
    assert "acryl-datahub" not in warning, "the message must name servers, not the client"

    with pytest.raises(ConfigurationError) as error:
        _source(tmp_path, _FakeGraph(server), strict_version=True)
    assert "acryl-datahub" not in str(error.value)


def test_unreadable_server_version_is_reported_as_unrecognised(tmp_path: Path):
    for version in ("not-a-version", None):
        source = _source(tmp_path, _FakeGraph(version))

        warnings = _warning_texts(source)
        assert len(warnings) == 1, version
        assert "not recognised" in warnings[0]


def test_datahub_cloud_is_reported_as_unrecognised(tmp_path: Path):
    # Cloud follows its own v0.3.x line, unrelated to the open-source minors.
    source = _source(tmp_path, _FakeGraph("v0.3.14", server_env="cloud"))

    warnings = _warning_texts(source)
    assert len(warnings) == 1
    assert "not recognised" in warnings[0]
    assert "Cloud" in warnings[0]


def test_without_a_graph_the_version_is_only_logged(tmp_path: Path, caplog):
    # file / console sinks: no server to compare, and no noise in the report.
    with caplog.at_level(logging.INFO, logger="datahub_yaml_source"):
        source = _source(tmp_path, None)

    assert _warning_texts(source) == []
    assert any("server version" in r.getMessage() for r in caplog.records)


def test_strict_version_fails_init_whenever_a_warning_would_be_raised(tmp_path: Path):
    for graph in (
        _FakeGraph(_server(_first_minor_above_range())),
        _FakeGraph("not-a-version"),
        _FakeGraph("v0.3.14", server_env="cloud"),
    ):
        with pytest.raises(ConfigurationError):
            _source(tmp_path, graph, strict_version=True)


def test_strict_version_without_a_graph_fails_and_suggests_datahub_api(tmp_path: Path):
    with pytest.raises(ConfigurationError, match="datahub_api"):
        _source(tmp_path, None, strict_version=True)
