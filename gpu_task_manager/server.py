"""HTTP server: serves the page, the latest readings and their history as JSON.

It only knows about the ``ReadingsSource`` interface, never the hardware. The
server samples the source on its own about once a second (see history.py);
requests are answered from those samples, never by reading the Cards.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .history import SAMPLE_INTERVAL_SECONDS, History, start_sampling
from .config import TemperatureThresholds
from .readings import ReadingsSource

STATIC_DIR = Path(__file__).parent / "static"

# Files in STATIC_DIR are served by bare name only; no folders, no "..".
_STATIC_NAME = re.compile(r"^[A-Za-z0-9_-]+\.(html|js|css)$")
_CONTENT_TYPES = {
    "html": "text/html; charset=utf-8",
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
}


class _SamplingServer(ThreadingHTTPServer):
    """A server that also stops its sampler thread when closed."""

    stop_sampling: Callable[[], None] = staticmethod(lambda: None)

    def server_close(self) -> None:
        self.stop_sampling()
        super().server_close()


def make_server(
    source: ReadingsSource,
    host: str,
    port: int,
    temperature_thresholds: TemperatureThresholds = TemperatureThresholds(),
    *,
    clock: Callable[[], float] = time.time,
    sample_interval_seconds: float = SAMPLE_INTERVAL_SECONDS,
) -> ThreadingHTTPServer:
    """Build (but don't start serving) a server that samples ``source``.

    Sampling starts here, so history builds up from the moment the server
    exists; ``server_close()`` stops it. Each readings response also carries
    ``temperature_thresholds`` from the config file, so the page colors
    temperatures without a second request.
    """
    history = History(source, clock=clock, sample_interval_seconds=sample_interval_seconds)
    history.sample()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
            url = urlsplit(self.path)
            path = url.path
            if path == "/api/readings":
                payload = history.read().to_json()
                payload["temperature_thresholds"] = temperature_thresholds.to_json()
                self._send_json(payload)
                return
            if path == "/api/history":
                since = parse_qs(url.query).get("since", [None])[-1]
                try:
                    since_time = None if since is None else float(since)
                except ValueError:
                    self._send(HTTPStatus.BAD_REQUEST, "text/plain; charset=utf-8", b"since must be a number")
                    return
                self._send_json(history.to_json(since=since_time))
                return
            name = "index.html" if path == "/" else path.removeprefix("/")
            match = _STATIC_NAME.match(name)
            file = STATIC_DIR / name
            if match is None or not file.is_file():
                self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not found")
                return
            self._send(HTTPStatus.OK, _CONTENT_TYPES[match.group(1)], file.read_bytes())

        def _send_json(self, value: object) -> None:
            body = json.dumps(value).encode("utf-8")
            self._send(HTTPStatus.OK, "application/json", body, cache=False)

        def _send(self, status: HTTPStatus, content_type: str, body: bytes, cache: bool = True) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if not cache:
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass  # one request a second per open page; keep the journal quiet

    server = _SamplingServer((host, port), Handler)
    server.daemon_threads = True
    server.stop_sampling = start_sampling(history, sample_interval_seconds)
    return server
