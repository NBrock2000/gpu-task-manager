"""The last hour of readings, held in memory only.

``History`` wraps a ``ReadingsSource``: ``sample()`` reads it once and keeps
the snapshot as the latest readings plus each Card's utilization in a bounded
buffer. ``start_sampling`` calls ``sample()`` about once a second on its own
thread, so history builds up whether or not a page is open. Nothing is written
to disk; a restart starts with an empty history.
"""

from __future__ import annotations

import math
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from typing import Any

from .readings import Readings, ReadingsSource

WINDOW_SECONDS = 3600
SAMPLE_INTERVAL_SECONDS = 1.0


class History:
    def __init__(
        self,
        source: ReadingsSource,
        clock: Callable[[], float] = time.time,
        window_seconds: int = WINDOW_SECONDS,
        sample_interval_seconds: float = SAMPLE_INTERVAL_SECONDS,
    ) -> None:
        self._source = source
        self._clock = clock
        self._window_seconds = window_seconds
        # One sample per interval fills the window; the maxlen keeps memory flat
        # even if the clock misbehaves.
        maxlen = math.ceil(window_seconds / sample_interval_seconds)
        # Each entry: (time, ((card index, utilization %), ...)).
        self._samples: deque[tuple[float, tuple[tuple[int, int], ...]]] = deque(maxlen=maxlen)
        self._latest: Readings | None = None
        self._lock = threading.Lock()

    def sample(self) -> None:
        """Read the source once and record the snapshot."""
        readings = self._source.read()
        now = self._clock()
        utilization = tuple((card.index, card.utilization_percent) for card in readings.cards)
        with self._lock:
            self._latest = readings
            self._samples.append((now, utilization))
            while self._samples and self._samples[0][0] <= now - self._window_seconds:
                self._samples.popleft()

    def read(self) -> Readings:
        """The latest sampled readings (sampling once if there are none yet)."""
        with self._lock:
            latest = self._latest
        if latest is None:
            self.sample()
            with self._lock:
                latest = self._latest
        assert latest is not None
        return latest

    def to_json(self, since: float | None = None) -> dict[str, Any]:
        """Utilization history, oldest first; only samples newer than ``since`` if given."""
        with self._lock:
            samples = [s for s in self._samples if since is None or s[0] > since]
        times = [t for t, _ in samples]
        series: dict[int, list[int]] = {}
        for _, utilization in samples:
            for index, percent in utilization:
                series.setdefault(index, []).append(percent)
        return {
            "window_seconds": self._window_seconds,
            "times": times,
            "cards": [{"index": i, "utilization_percent": v} for i, v in series.items()],
        }


def start_sampling(history: History, interval_seconds: float = SAMPLE_INTERVAL_SECONDS) -> Callable[[], None]:
    """Sample ``history`` every ``interval_seconds`` on a background thread.

    Returns a function that stops the thread and waits for it to finish.
    """
    stop = threading.Event()

    def run() -> None:
        while not stop.wait(interval_seconds):
            try:
                history.sample()
            except Exception:  # a failed read skips one sample; keep sampling
                traceback.print_exc()

    thread = threading.Thread(target=run, name="gpu-task-manager-sampler", daemon=True)
    thread.start()

    def stop_sampling() -> None:
        stop.set()
        thread.join()

    return stop_sampling
