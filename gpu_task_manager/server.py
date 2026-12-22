"""HTTP server: serves the page, the latest readings and their history as JSON,
and sets a Card's Power limit for a browser that knows the power password.

It only knows about the ``ReadingsSource`` and ``PowerLimitSetter`` interfaces,
never the hardware. The server samples the source on its own about once a second
(see history.py); requests are answered from those samples, never by reading the Cards.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .config import OtherMachine, TemperatureThresholds
from .history import SAMPLE_INTERVAL_SECONDS, History, start_sampling
from .power import UNLOCK_SECONDS, PowerLimitError, PowerLimitSetter, PowerUnlocks, power_limit_range_problem
from .power_password import PowerPasswordChecks, TooManyWrongPasswords
from .readings import Readings, ReadingsSource

STATIC_DIR = Path(__file__).parent / "static"

# Files in STATIC_DIR are served by bare name only; no folders, no "..".
_STATIC_NAME = re.compile(r"^[A-Za-z0-9_-]+\.(html|js|css)$")
_CONTENT_TYPES = {
    "html": "text/html; charset=utf-8",
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
}

UNLOCK_COOKIE = "power_unlock"
READ_ONLY_REFUSAL = "This GPU Task Manager is read-only: Power limits can't be changed here."
MAX_BODY_BYTES = 4096


class _Refusal(Exception):
    """A POST that changes nothing: the HTTP status and the reason shown on the page."""

    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


def _is_whole_number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_power_limit_request(raw: bytes) -> tuple[int, int, str | None]:
    """``{"card": 0, "watts": 250, "password": "..."}`` -> (card, watts, password or None)."""
    try:
        body = json.loads(raw)
    except (UnicodeDecodeError, ValueError):
        body = None
    if not isinstance(body, dict):
        raise _Refusal(HTTPStatus.BAD_REQUEST, 'Send JSON like {"card": 0, "watts": 250}.')
    card, watts, password = body.get("card"), body.get("watts"), body.get("password")
    if not _is_whole_number(card) or not _is_whole_number(watts):
        raise _Refusal(HTTPStatus.BAD_REQUEST, "Choose a Card and a whole number of watts.")
    if password is not None and not isinstance(password, str):
        raise _Refusal(HTTPStatus.BAD_REQUEST, "The power password must be text.")
    return card, watts, password


def _check_in_range(readings: Readings, card_index: int, watts: int) -> None:
    """The helper's own check, made here against the latest readings for a quick clear answer."""
    card = next((c for c in readings.cards if c.index == card_index), None)
    power_limit_range = None if card is None else (card.power_limit_min_watts, card.power_limit_max_watts)
    problem = power_limit_range_problem(card_index, watts, power_limit_range)
    if problem:
        raise _Refusal(HTTPStatus.UNPROCESSABLE_ENTITY, problem)


class _SamplingServer(ThreadingHTTPServer):
    """A server that also stops its sampler thread when closed."""

    # The stdlib default backlog is 5; on Linux a burst of more connections than that
    # (several tabs, or many power-password attempts at once) gets some of them reset.
    request_queue_size = 64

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
    power_limit_setter: PowerLimitSetter | None = None,
    power_password_hash: str | None = None,
    read_only: bool = False,
    other_machines: tuple[OtherMachine, ...] = (),
    allowed_origins: tuple[str, ...] = (),
) -> ThreadingHTTPServer:
    """Build (but don't start serving) a server that samples ``source``.

    Sampling starts here, so history builds up from the moment the server
    exists; ``server_close()`` stops it. Each readings response also carries
    ``temperature_thresholds`` from the config file, so the page colors
    temperatures without a second request.

    ``POST /api/power-limit`` changes a Card's Power limit through
    ``power_limit_setter`` once the browser has given the password matching
    ``power_password_hash``; that browser then stays unlocked for ``UNLOCK_SECONDS``
    (timed by ``clock``). With no setter or no password nothing can be changed.
    Passwords are checked one at a time, and guessing pauses after a few wrong
    ones (see ``PowerPasswordChecks``).

    With ``read_only`` the readings say so (the page then hides the Power limit
    setter), and ``POST /api/power-limit`` and ``GET /api/power-unlock`` are refused
    whatever setter or password was given.

    The readings also name ``other_machines``, whose readings the page's browser
    fetches straight from their own installs. A page served from one of
    ``allowed_origins`` may read this install's readings and history from a browser
    (CORS); nothing else is opened up to other pages.
    """
    history = History(source, clock=clock, sample_interval_seconds=sample_interval_seconds)
    history.sample()
    unlocks = PowerUnlocks(clock=clock)
    power_limit_change = threading.Lock()
    if read_only:
        power_limit_setter = power_password_hash = None
    password_checks = None if power_password_hash is None else PowerPasswordChecks(power_password_hash, clock)

    class Handler(BaseHTTPRequestHandler):
        # Set when this request entered the right password; sent as the unlock cookie.
        new_unlock_token: str | None = None

        def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
            url = urlsplit(self.path)
            path = url.path
            if path == "/api/readings":
                payload = history.read().to_json()
                payload["temperature_thresholds"] = temperature_thresholds.to_json()
                payload["read_only"] = read_only
                payload["other_machines"] = [machine.to_json() for machine in other_machines]
                self._send_json(payload, cors=True)
                return
            if path == "/api/history":
                since = parse_qs(url.query).get("since", [None])[-1]
                try:
                    since_time = None if since is None else float(since)
                except ValueError:
                    self._send(
                        HTTPStatus.BAD_REQUEST, "text/plain; charset=utf-8", b"since must be a number", cors=True
                    )
                    return
                self._send_json(history.to_json(since=since_time), cors=True)
                return
            if path == "/api/power-unlock":
                if read_only:
                    self._refuse_read_only()
                    return
                token = self._unlock_token()
                self._send_json({"unlocked": unlocks.is_unlocked(token), "seconds_left": unlocks.seconds_left(token)})
                return
            name = "index.html" if path == "/" else path.removeprefix("/")
            match = _STATIC_NAME.match(name)
            file = STATIC_DIR / name
            if match is None or not file.is_file():
                self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not found")
                return
            self._send(HTTPStatus.OK, _CONTENT_TYPES[match.group(1)], file.read_bytes())

        def do_POST(self) -> None:  # noqa: N802 (stdlib naming)
            # Read the body before any answer, even a refusal: closing the connection with
            # it unread makes Windows reset it, and the browser then never sees the answer.
            body = self._read_body()
            if urlsplit(self.path).path != "/api/power-limit":
                self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not found")
                return
            if read_only:
                self._refuse_read_only()
                return
            token = self._unlock_token()
            try:
                self._send_json(self._set_power_limit(token, body))
            except _Refusal as refusal:
                # A right password still unlocks the browser even if the change itself is refused.
                unlocked = unlocks.is_unlocked(self.new_unlock_token or token)
                self._send_json({"error": str(refusal), "unlocked": unlocked}, status=refusal.status)

        def _read_body(self) -> bytes | None:
            """The request body, or None if it is missing or longer than ``MAX_BODY_BYTES``."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if not 0 < length <= MAX_BODY_BYTES:
                self.close_connection = True
                return None
            return self.rfile.read(length)

        def _set_power_limit(self, token: str | None, body: bytes | None) -> dict[str, object]:
            self._refuse_other_sites()
            if body is None:
                raise _Refusal(HTTPStatus.BAD_REQUEST, "Send a short JSON body.")
            card, watts, password = _parse_power_limit_request(body)
            if power_limit_setter is None or power_password_hash is None:
                raise _Refusal(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "No power password is set, so Power limits can't be changed from the page. "
                    "Run sudo ./install.sh on the Machine to set one.",
                )
            if not unlocks.is_unlocked(token):
                if not password:
                    raise _Refusal(HTTPStatus.UNAUTHORIZED, "Enter the power password to change a Power limit.")
                assert password_checks is not None  # set whenever power_password_hash is
                try:
                    right = password_checks.check(password)
                except TooManyWrongPasswords as pause:
                    raise _Refusal(HTTPStatus.TOO_MANY_REQUESTS, str(pause)) from None
                if not right:
                    raise _Refusal(HTTPStatus.UNAUTHORIZED, "Wrong power password. The Power limit was not changed.")
                token = self.new_unlock_token = unlocks.unlock()
            _check_in_range(history.read(), card, watts)
            try:
                # One change at a time: each rewrites the whole boot file (see the helper).
                with power_limit_change:
                    boot_problem = power_limit_setter.set_power_limit(card, watts)
            except PowerLimitError as error:
                raise _Refusal(HTTPStatus.BAD_GATEWAY, str(error)) from None
            return {
                "card": card,
                "power_limit_watts": watts,
                "unlocked": True,
                "seconds_left": unlocks.seconds_left(token),
                "boot_power_limit_saved": boot_problem is None,
                "boot_power_limit_problem": boot_problem,
            }

        def _refuse_read_only(self) -> None:
            self._send_json(
                {"error": READ_ONLY_REFUSAL, "read_only": True, "unlocked": False}, status=HTTPStatus.FORBIDDEN
            )

        def _refuse_other_sites(self) -> None:
            # Another site's form can't send JSON without asking first (a CORS preflight,
            # which this server never answers); browsers also say where a request came
            # from; and the unlock cookie is SameSite=Strict on top of both.
            content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if content_type != "application/json":
                raise _Refusal(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send the change as JSON.")
            fetch_site = self.headers.get("Sec-Fetch-Site")
            origin = self.headers.get("Origin")
            host = self.headers.get("Host")
            if (fetch_site is not None and fetch_site not in ("same-origin", "none")) or (
                origin is not None and origin not in (f"http://{host}", f"https://{host}")
            ):
                raise _Refusal(HTTPStatus.FORBIDDEN, "Power limits can only be changed from this page.")

        def _unlock_token(self) -> str | None:
            try:
                morsel = SimpleCookie(self.headers.get("Cookie") or "").get(UNLOCK_COOKIE)
            except CookieError:
                return None
            return morsel.value if morsel else None

        def _send_json(self, value: object, status: HTTPStatus = HTTPStatus.OK, *, cors: bool = False) -> None:
            body = json.dumps(value).encode("utf-8")
            self._send(status, "application/json", body, cache=False, cors=cors)

        def _send(
            self, status: HTTPStatus, content_type: str, body: bytes, cache: bool = True, *, cors: bool = False
        ) -> None:
            """``cors`` only for the readings and history answers, the only ones other pages may read."""
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if not cache:
                self.send_header("Cache-Control", "no-store")
            if cors:
                # Simple GETs only: no preflight is ever answered, so POSTs stay same-page.
                self.send_header("Vary", "Origin")
                origin = self.headers.get("Origin")
                if origin in allowed_origins:
                    self.send_header("Access-Control-Allow-Origin", origin)
            if self.new_unlock_token:
                self.send_header(
                    "Set-Cookie",
                    f"{UNLOCK_COOKIE}={self.new_unlock_token}; Max-Age={UNLOCK_SECONDS}; Path=/; "
                    "HttpOnly; SameSite=Strict",
                )
                self.new_unlock_token = None
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass  # one request a second per open page; keep the journal quiet

    server = _SamplingServer((host, port), Handler)
    server.daemon_threads = True
    server.stop_sampling = start_sampling(history, sample_interval_seconds)
    return server
