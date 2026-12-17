"""The power password: only a salted, deliberately slow hash of it is ever stored.

install.sh asks for the password and stores ``hash_power_password(...)`` in a file
the service can read but not change (``python -m gpu_task_manager.power_password``
reads the password from stdin and prints the hash).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import sys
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


def read_power_password_hash(path: Path) -> str | None:
    """The stored hash, or None if no power password has been set."""
    try:
        stored = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    return stored or None


if __name__ == "__main__":
    print(hash_power_password(sys.stdin.readline().rstrip("\r\n")))
