"""Authentication preflight: is the GMS token accepted by the server?

The pipeline only probes `GET /config`, which many deployments serve without
authentication, so a wrong or expired token was only found when the sink
first wrote -- and never under `--dry-run`. One authenticated GraphQL call
(`me`) gives the same verdict as a write, before anything is emitted.
"""

import logging
import re

from datahub.cli.config_utils import get_url_from_env
from datahub.configuration.common import ConfigurationError, OperationalError
from datahub.configuration.env_vars import get_gms_token
from datahub.ingestion.api.source import CapabilityReport, SourceReport
from datahub.ingestion.graph.client import DataHubGraph
from datahub.ingestion.graph.config import DatahubClientConfig
from requests import HTTPError

logger = logging.getLogger(__name__)

CREDENTIALS_CAPABILITY = "DataHub credentials"
"""The `test_connection` capability that carries this check's verdict."""

_ME_QUERY = "{ me { corpUser { urn } } }"
_REJECTED_STATUSES = (401, 403)
_BASE64URL_PART = r"[A-Za-z0-9_-]+={0,2}"
_JWT = re.compile(rf"{_BASE64URL_PART}\.{_BASE64URL_PART}\.{_BASE64URL_PART}")


def _token_hint(token: str | None) -> str:
    """Why the token may be wrong, from its shape alone -- never its value."""
    if not token:
        return " No token is configured."
    if not _JWT.fullmatch(token.strip()):
        return (
            " The configured token is not a JWT; DataHub personal access tokens start with 'eyJ'."
        )
    return ""


def _rejected_status(error: Exception) -> int | None:
    """The 401/403 status behind an `execute_graphql` failure, if that is what it was."""
    if not isinstance(error, OperationalError):
        return None
    cause = error.__cause__
    if isinstance(cause, HTTPError) and cause.response is not None:
        status = cause.response.status_code
        if status in _REJECTED_STATUSES:
            return status
    return None


def check_credentials(graph: DataHubGraph | None, report: SourceReport) -> None:
    """Raise `ConfigurationError` when the server rejects the graph's token.

    `graph` is None when the run has no graph (a `file` / `console` sink, no
    `datahub_api`): nothing is sent with a token, so this is only logged.

    Any other failure of the call (network error, 5xx, a GraphQL error) is
    one warning on `report`: it says nothing about the token, and the sink
    may still complete the run.
    """
    if graph is None:
        logger.info("No DataHub graph in this run: the DataHub credentials are not checked.")
        return
    server = graph.config.server
    try:
        graph.execute_graphql(_ME_QUERY)
    except Exception as e:
        status = _rejected_status(e)
        if status is None:
            report.warning(
                title="DataHub credentials not checked",
                message="The access token could not be checked against the DataHub "
                "server; ingestion continues.",
                context=f"server {server}: {type(e).__name__}: {e}",
            )
            return
        raise ConfigurationError(
            f"The DataHub server at {server} rejected the access token "
            f"(HTTP {status}). Check the token configured in 'sink.config.token' or "
            f"'datahub_api.token'.{_token_hint(graph.config.token)}"
        ) from None


def check_credentials_from_env() -> CapabilityReport | None:
    """The same check for `test_connection`, which gets no graph.

    It reads the server and token from DATAHUB_GMS_URL / DATAHUB_GMS_TOKEN,
    as the UI's executor sets them for a recipe. None when no server is set.
    """
    server = get_url_from_env()
    if not server:
        return None
    report = SourceReport()
    try:
        with DataHubGraph(DatahubClientConfig(server=server, token=get_gms_token())) as graph:
            check_credentials(graph, report)
    except ConfigurationError as e:
        return CapabilityReport(capable=False, failure_reason=str(e))
    except Exception as e:
        # A malformed DATAHUB_GMS_URL: a credentials failure, not a path one.
        return CapabilityReport(
            capable=False, failure_reason=f"DataHub credentials not checked: {e}"
        )
    if report.warnings:
        warning = next(iter(report.warnings))
        reason = f"{warning.title}: {'; '.join(warning.context)}"
        return CapabilityReport(capable=False, failure_reason=reason)
    return CapabilityReport(capable=True)
