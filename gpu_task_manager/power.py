"""Changing a Card's Power limit, and the 15-minute unlock after the power password.

The server only knows the ``PowerLimitSetter`` interface. On the Machine it is
``SudoHelperPowerLimitSetter``, which runs the root-only helper (docs/adr/0001);
with simulated Cards it is the ``SimulatedReadingsSource`` itself.
"""

from __future__ import annotations

import math
import secrets
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Protocol

# Where install.sh puts helper/set_power_limit.py; root-owned, outside the clone.
HELPER_PATH = "/usr/local/libexec/gpu-task-manager/set-power-limit"
# The page's copy says the same (UNLOCK_MINUTES in web/src/powerSetter.ts); keep them in step.
UNLOCK_SECONDS = 15 * 60
HELPER_REFUSED = 2
# The live Power limit was set, but the Boot power limit was not saved.
HELPER_BOOT_NOT_SAVED = 3


class PowerLimitError(Exception):
    """The Power limit was not changed; the message says why, in words for the page."""


def power_limit_range_problem(
    card_index: int, watts: float, power_limit_range: tuple[float, float] | None
) -> str | None:
    """Why ``watts`` can't be Card ``card_index``'s Power limit, in words for the page, or None if it can.

    ``power_limit_range`` is the Card's own (min, max) in watts, or None if there is
    no such Card. The root-only helper keeps its own copy of this check on purpose.
    """
    if power_limit_range is None:
        return f"There is no Card {card_index} on this Machine."
    low, high = power_limit_range
    if not low <= watts <= high:
        return f"Card {card_index}'s Power limit must be between {low:g} and {high:g} W, not {watts:g} W."
    return None


class PowerLimitSetter(Protocol):
    def set_power_limit(self, card_index: int, watts: int) -> str | None:
        """Set Card ``card_index``'s live and Boot power limit, or raise ``PowerLimitError``.

        Returns None when both were set, or (in words for the page) why only the
        live Power limit was set and the Boot power limit was not saved.
        """
        ...


class SudoHelperPowerLimitSetter:
    """Runs ``sudo -n HELPER CARD WATTS``; the sudo rule allows only that helper."""

    def __init__(
        self, helper_path: str = HELPER_PATH, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
    ) -> None:
        self._helper_path = helper_path
        self._run = run

    def set_power_limit(self, card_index: int, watts: int) -> str | None:
        try:
            done = self._run(
                ["sudo", "-n", self._helper_path, str(card_index), str(watts)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PowerLimitError(f"Could not run the Power limit helper: {error}") from None
        if done.returncode == 0:
            return None
        reason = (done.stderr or done.stdout).strip()
        if done.returncode == HELPER_BOOT_NOT_SAVED:
            return done.stderr.strip() or "The Boot power limit was not saved."
        if done.returncode == HELPER_REFUSED:
            raise PowerLimitError(reason)
        if reason.startswith("sudo:"):
            raise PowerLimitError(
                f"The service is not allowed to run the Power limit helper ({reason}). "
                "Rerun sudo ./install.sh on the Machine."
            )
        raise PowerLimitError(reason or f"The Power limit helper failed (exit {done.returncode}).")


class PowerUnlocks:
    """Browsers that entered the power password, by random token, for 15 minutes each.

    Kept in memory only: a restart locks every browser again.
    """

    def __init__(self, clock: Callable[[], float] = time.time, seconds: float = UNLOCK_SECONDS) -> None:
        self._clock = clock
        self._seconds = seconds
        self._expiry: dict[str, float] = {}
        self._lock = threading.Lock()

    def unlock(self) -> str:
        token = secrets.token_urlsafe(32)
        now = self._clock()
        with self._lock:
            self._expiry = {t: e for t, e in self._expiry.items() if e > now}
            self._expiry[token] = now + self._seconds
        return token

    def _remaining(self, token: str | None) -> float:
        if not token:
            return 0.0
        with self._lock:
            expiry = self._expiry.get(token)
        return 0.0 if expiry is None else max(0.0, expiry - self._clock())

    def seconds_left(self, token: str | None) -> int:
        """Whole seconds until this browser locks again (0 if it is locked)."""
        return math.ceil(self._remaining(token))

    def is_unlocked(self, token: str | None) -> bool:
        return self._remaining(token) > 0
