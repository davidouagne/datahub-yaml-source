"""Authentication preflight (issue #197).

Seams: `YamlSource(config, ctx)` and `YamlSource.test_connection(config_dict)`,
both against a real `DataHubGraph` talking to a local HTTP server that plays
GMS: `/config` answers 200 whatever the token (as on real deployments), and
`/api/graphql` answers the status the test chooses.
"""

import base64
import functools
import json
import logging
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.graph.client import DataHubGraph
from datahub.ingestion.graph.config import DatahubClientConfig
from datahub.ingestion.run.pipeline import Pipeline, PipelineInitError
from datahub.utilities import server_config_util

from datahub_yaml_source.credentials import CREDENTIALS_CAPABILITY
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig


def _b64url(data: dict | str) -> str:
    raw = json.dumps(data) if isinstance(data, dict) else data
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


# A JWT in shape only (header.payload.signature), not a credential. Built at
# run time so that secret scanners don't flag a JWT literal in the source.
JWT_TOKEN = ".".join(
    [_b64url({"alg": "HS256"}), _b64url({"type": "PERSONAL"}), _b64url("signature")]
)
NOT_A_JWT = "c2VjcmV0LXRva2VuLXZhbHVlLW5vdC1hLWp3dA=="
DROP_CONNECTION = 0  # graphql_status that closes the socket without answering


class FakeGms:
    """What the fake GMS answers, and what it was asked."""

    def __init__(self) -> None:
        self.graphql_status = 200
        self.graphql_calls = 0
        self.url = ""


@pytest.fixture
def gms() -> Iterator[FakeGms]:
    state = FakeGms()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status: int, body: dict) -> None:
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            if self.path.startswith("/config"):
                self._reply(
                    200,
                    {"noCode": "true", "versions": {"acryldata/datahub": {"version": "v1.7.0"}}},
                )
            else:
                self._reply(404, {})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            self.rfile.read(length)
            if self.path.startswith("/api/graphql"):
                state.graphql_calls += 1
                if state.graphql_status == DROP_CONNECTION:
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                elif state.graphql_status == 200:
                    self._reply(200, {"data": {"me": {"corpUser": {"urn": "urn:li:corpuser:x"}}}})
                else:
                    self._reply(state.graphql_status, {"message": "Unauthorized"})
            else:
                self._reply(404, {})

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def _graph(gms: FakeGms, token: str | None) -> DataHubGraph:
    graph = DataHubGraph(DatahubClientConfig(server=gms.url, token=token, retry_max_times=0))
    graph.test_connection()
    return graph


def _source(tmp_path: Path, graph: DataHubGraph | None, **config_kwargs: object) -> YamlSource:
    ctx = PipelineContext(run_id="test-run", graph=graph)
    return YamlSource(YamlSourceConfig(path=str(tmp_path), **config_kwargs), ctx)


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_token_stops_the_source_before_anything_is_emitted(
    tmp_path: Path, gms: FakeGms, status: int
):
    gms.graphql_status = status

    with pytest.raises(ConfigurationError) as raised:
        _source(tmp_path, _graph(gms, JWT_TOKEN))

    message = str(raised.value)
    assert "token" in message
    assert "rejected" in message
    assert gms.url in message
    assert "sink.config.token" in message
    assert "datahub_api.token" in message


def test_a_rejected_token_that_is_not_a_jwt_gets_a_hint_without_its_value(
    tmp_path: Path, gms: FakeGms
):
    gms.graphql_status = 401

    with pytest.raises(ConfigurationError) as raised:
        _source(tmp_path, _graph(gms, NOT_A_JWT))

    message = str(raised.value)
    assert "not a JWT" in message
    assert "eyJ" in message
    assert NOT_A_JWT not in message
    assert NOT_A_JWT[:6] not in message


def test_a_rejected_jwt_gets_no_hint(tmp_path: Path, gms: FakeGms):
    gms.graphql_status = 401

    with pytest.raises(ConfigurationError) as raised:
        _source(tmp_path, _graph(gms, JWT_TOKEN))

    assert "not a JWT" not in str(raised.value)
    assert JWT_TOKEN not in str(raised.value)


def test_a_rejected_run_without_any_token_says_so(tmp_path: Path, gms: FakeGms):
    gms.graphql_status = 401

    with pytest.raises(ConfigurationError, match="No token is configured"):
        _source(tmp_path, _graph(gms, None))


def test_an_accepted_token_changes_nothing(tmp_path: Path, gms: FakeGms):
    # Also what a server with metadata service authentication disabled answers.
    source = _source(tmp_path, _graph(gms, JWT_TOKEN))

    assert gms.graphql_calls == 1
    assert len(source.report.warnings) == 0
    assert len(source.report.failures) == 0


@pytest.mark.parametrize("status", [500, 503, DROP_CONNECTION])
def test_a_server_or_network_error_warns_once_and_continues(
    tmp_path: Path, gms: FakeGms, status: int
):
    gms.graphql_status = status

    source = _source(tmp_path, _graph(gms, NOT_A_JWT))

    warnings = list(source.report.warnings)
    assert len(warnings) == 1
    assert warnings[0].title == "DataHub credentials not checked"
    assert NOT_A_JWT not in str(source.report.as_obj())


def test_check_credentials_false_skips_the_call(tmp_path: Path, gms: FakeGms):
    gms.graphql_status = 401

    source = _source(tmp_path, _graph(gms, NOT_A_JWT), check_credentials=False)

    assert gms.graphql_calls == 0
    assert len(source.report.warnings) == 0


def test_without_a_graph_the_check_is_skipped_and_logged(tmp_path: Path, caplog):
    with caplog.at_level(logging.INFO, logger="datahub_yaml_source"):
        source = _source(tmp_path, None)

    assert len(source.report.warnings) == 0
    assert any(
        r.levelno == logging.INFO and "credentials" in r.getMessage() for r in caplog.records
    )


def _test_connection(tmp_path: Path, **config: object):
    return YamlSource.test_connection({"path": str(tmp_path), **config})


@pytest.fixture
def gms_env(gms: FakeGms, monkeypatch) -> FakeGms:
    """The GMS URL in the environment, as the UI's executor sets it for a recipe."""
    for name in ("DATAHUB_GMS_HOST", "DATAHUB_GMS_PORT", "DATAHUB_GMS_PROTOCOL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATAHUB_GMS_URL", gms.url)
    return gms


def test_test_connection_reports_a_rejected_token_as_a_failed_capability(
    tmp_path: Path, gms_env: FakeGms, monkeypatch
):
    monkeypatch.setenv("DATAHUB_GMS_TOKEN", NOT_A_JWT)
    gms_env.graphql_status = 401

    report = _test_connection(tmp_path)

    assert report.basic_connectivity is not None and report.basic_connectivity.capable
    assert report.capability_report is not None
    capability = report.capability_report[CREDENTIALS_CAPABILITY]
    assert not capability.capable
    assert "rejected" in (capability.failure_reason or "")
    assert NOT_A_JWT not in (capability.failure_reason or "")


def test_test_connection_reports_an_accepted_token_as_capable(
    tmp_path: Path, gms_env: FakeGms, monkeypatch
):
    monkeypatch.setenv("DATAHUB_GMS_TOKEN", JWT_TOKEN)

    report = _test_connection(tmp_path)

    assert report.capability_report is not None
    assert report.capability_report[CREDENTIALS_CAPABILITY].capable


def test_test_connection_skips_the_check_without_a_gms_url(tmp_path: Path, monkeypatch):
    for name in ("DATAHUB_GMS_URL", "DATAHUB_GMS_HOST", "DATAHUB_GMS_PORT"):
        monkeypatch.delenv(name, raising=False)

    report = _test_connection(tmp_path)

    assert CREDENTIALS_CAPABILITY not in (report.capability_report or {})


def test_test_connection_honours_check_credentials_false(
    tmp_path: Path, gms_env: FakeGms, monkeypatch
):
    monkeypatch.setenv("DATAHUB_GMS_TOKEN", NOT_A_JWT)
    gms_env.graphql_status = 401

    report = _test_connection(tmp_path, check_credentials=False)

    assert gms_env.graphql_calls == 0
    assert CREDENTIALS_CAPABILITY not in (report.capability_report or {})


def test_test_connection_reports_an_unreachable_check_as_not_capable(
    tmp_path: Path, gms_env: FakeGms, monkeypatch
):
    monkeypatch.setenv("DATAHUB_GMS_TOKEN", JWT_TOKEN)
    # The SDK's retry default is read at import time; without this the dropped
    # connection is retried with backoff for half a minute.
    monkeypatch.setattr(
        "datahub_yaml_source.credentials.DatahubClientConfig",
        functools.partial(DatahubClientConfig, retry_max_times=0),
    )
    gms_env.graphql_status = DROP_CONNECTION

    report = _test_connection(tmp_path)

    assert report.capability_report is not None
    capability = report.capability_report[CREDENTIALS_CAPABILITY]
    assert not capability.capable
    assert "not checked" in (capability.failure_reason or "")


def test_a_dry_run_pipeline_with_a_rejected_token_fails_at_start_up(
    tmp_path: Path, gms: FakeGms, monkeypatch
):
    # The CI gate this issue is about: `datahub ingest --dry-run` never writes,
    # so before the preflight it stayed green with a bad token.
    monkeypatch.setenv("DATAHUB_TELEMETRY_ENABLED", "false")
    # The datahub-rest sink stores the server config in a process-wide dict,
    # which later pipelines read (e.g. to emit `status` as a PATCH): keep
    # this fake v1.7.0 server out of the other tests.
    monkeypatch.setattr(server_config_util, "global_debug", {})
    gms.graphql_status = 401
    (tmp_path / "tags.yml").write_text("kind: TAG\nname: pii\n")
    recipe = {
        "source": {"type": "yaml", "config": {"path": str(tmp_path)}},
        "sink": {"type": "datahub-rest", "config": {"server": gms.url, "token": NOT_A_JWT}},
    }

    with pytest.raises(PipelineInitError) as raised:
        Pipeline.create(recipe, dry_run=True)

    cause = raised.value.__cause__
    assert isinstance(cause, ConfigurationError)
    assert "rejected the access token" in str(cause)
    assert NOT_A_JWT not in str(cause)
