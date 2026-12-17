"""HTTP server: serves the page and the latest readings as JSON.

It only knows about the ``ReadingsSource`` interface, never the hardware.
"""

from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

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


def make_server(
    source: ReadingsSource,
    host: str,
    port: int,
    temperature_thresholds: TemperatureThresholds = TemperatureThresholds(),
) -> ThreadingHTTPServer:
    """Build (but don't start) a server that reads from ``source``.

    Each readings response also carries ``temperature_thresholds`` from the
    config file, so the page colors temperatures without a second request.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
            path = urlsplit(self.path).path
            if path == "/api/readings":
                payload = source.read().to_json()
                payload["temperature_thresholds"] = temperature_thresholds.to_json()
                body = json.dumps(payload).encode("utf-8")
                self._send(HTTPStatus.OK, "application/json", body, cache=False)
                return
            name = "index.html" if path == "/" else path.removeprefix("/")
            match = _STATIC_NAME.match(name)
            file = STATIC_DIR / name
            if match is None or not file.is_file():
                self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not found")
                return
            self._send(HTTPStatus.OK, _CONTENT_TYPES[match.group(1)], file.read_bytes())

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

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server
