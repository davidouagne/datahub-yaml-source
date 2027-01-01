"""A DataHub server that holds the aspects it is given, for commands that connect by HTTP."""

import json
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.emitter.serialization_helper import pre_json_transform

_TIMESERIES = "/aspects?action=getTimeseriesAspectValues"


class FakeGms:
    """Answers the reads of an aspect and refuses everything else.

    The aspects are the JSON of their classes, by URN and name, so that a test can change
    what the server holds.
    """

    def __init__(self, mcps: Iterable[MetadataChangeProposalWrapper] = ()) -> None:
        self.aspects: dict[tuple[str, str], dict[str, Any]] = {}
        self._types: dict[str, str] = {}
        for mcp in mcps:
            assert mcp.entityUrn and mcp.aspectName and mcp.aspect
            self.aspects[mcp.entityUrn, mcp.aspectName] = mcp.aspect.to_obj()
            self._types[mcp.aspectName] = mcp.aspect.RECORD_SCHEMA.fullname.replace(
                ".pegasus2avro", ""
            )
        self.requests: list[str] = []  # "<method> <path>", as received.
        self.refuses_the_token = False
        self.version = "v1.10.0"
        self.url = ""

    def answer(self, method: str, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        self.requests.append(f"{method} {path}")
        if (method, path) == ("GET", "/config"):
            return 200, {
                "noCode": "true",
                "versions": {"acryldata/datahub": {"version": self.version}},
            }
        if self.refuses_the_token:
            return 401, {}
        url = urlparse(path)
        if method == "GET" and url.path.startswith("/aspects/"):
            name = parse_qs(url.query)["aspect"][0]
            aspect = self.aspects.get((unquote(url.path.removeprefix("/aspects/")), name))
            if aspect is None:
                return 404, {}
            return 200, {"aspect": {self._types[name]: pre_json_transform(aspect)}}
        if (method, path) == ("POST", _TIMESERIES):  # A read, in spite of its method.
            aspect = self.aspects.get((body["urn"], body["aspect"]))
            wanted = [c for either in body["filter"]["or"] for c in either["and"]]
            if aspect and all([str(aspect[c["field"]])] == c["values"] for c in wanted):
                values = [{"aspect": {"value": json.dumps(aspect)}}]
            else:
                values = []
            return 200, {"value": {"values": values}}
        return 400, {"message": f"{method} {path} is not a read"}

    @property
    def writes(self) -> list[str]:
        """Every request but the reads."""
        return [
            r for r in self.requests if r.partition(" ")[0] != "GET" and r != f"POST {_TIMESERIES}"
        ]


@contextmanager
def serving(gms: FakeGms) -> Iterator[FakeGms]:
    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            status, answer = gms.answer(self.command, self.path, body)
            content = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _answer

        def log_message(self, *_: Any) -> None: ...

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    gms.url = f"http://127.0.0.1:{server.server_port}"
    try:
        yield gms
    finally:
        server.shutdown()
        server.server_close()
