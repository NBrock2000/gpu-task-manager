"""The power password: only a salted, deliberately slow hash of it is ever stored.

install.sh asks for the password and stores ``hash_power_password(...)`` in a file
the service can read but not change (``python -m gpu_task_manager.power_password``
reads the password from stdin and prints the hash).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import math
import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

# scrypt cost: about 50 ms and 16 MB per check, so guessing is slow.
_N, _R, _P = 2**14, 8, 1
_KEY_BYTES = 32


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          maxmem=256 * 1024 * 1024, dklen=_KEY_BYTES)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def hash_power_password(password: str) -> str:
    """``scrypt$N$r$p$salt$key`` (salt and key base64)."""
    salt = os.urandom(16)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(_scrypt(password, salt, _N, _R, _P))}"


def check_power_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, key = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(key, validate=True)
        actual = _scrypt(password, base64.b64decode(salt, validate=True), int(n), int(r), int(p))
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


class TooManyWrongPasswords(Exception):
    """Password attempts are paused; the message says when to try again, in words for the page."""


class PowerPasswordChecks:
    """Checks the power password one attempt at a time and pauses guessing.

    Only one check runs at a time (each takes about 16 MB), and after ``max_wrong``
    wrong passwords within ``window_seconds`` every attempt, right or wrong, is
    refused for ``pause_seconds`` without being checked. The pause is for the
    whole server, not one browser: a browser that is already unlocked is never
    asked for the password, so it can still change Power limits.
    """

    def __init__(
        self,
        stored_hash: str,
        clock: Callable[[], float] = time.time,
        *,
        check: Callable[[str, str], bool] = check_power_password,
        max_wrong: int = 5,
        window_seconds: float = 60,
        pause_seconds: float = 60,
    ) -> None:
        self._stored_hash = stored_hash
        self._clock = clock
        self._check = check
        self._max_wrong = max_wrong
        self._window_seconds = window_seconds
        self._pause_seconds = pause_seconds
        self._wrong_at: list[float] = []
        self._paused_until = 0.0
        self._one_at_a_time = threading.Lock()

    def check(self, password: str) -> bool:
        """True if ``password`` is right; raises ``TooManyWrongPasswords`` while paused."""
        with self._one_at_a_time:
            now = self._clock()
            if now < self._paused_until:
                seconds = math.ceil(self._paused_until - now)
                raise TooManyWrongPasswords(f"Too many wrong power passwords. Try again in {seconds} seconds.")
            if self._check(password, self._stored_hash):
                return True
            self._wrong_at = [t for t in self._wrong_at if t > now - self._window_seconds] + [now]
            if len(self._wrong_at) >= self._max_wrong:
                self._paused_until = now + self._pause_seconds
                self._wrong_at = []
            return False


def read_power_password_hash(path: Path) -> str | None:
    """The stored hash, or None if no power password has been set."""
    try:
        stored = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    return stored or None


if __name__ == "__main__":
    print(hash_power_password(sys.stdin.readline().rstrip("\r\n")))
