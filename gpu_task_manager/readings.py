"""The readings source: the one place Card and System memory readings come from.

Everything else in the app (the HTTP server, and later the history buffer)
asks a ``ReadingsSource`` for a ``Readings`` snapshot and never talks to the
hardware directly. ``SimulatedReadingsSource`` (simulated.py) stands in for
the real NVML-backed source in tests and local runs.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class CardReading:
    """One Card at one moment."""

    index: int
    name: str
    utilization_percent: int
    vram_used_bytes: int
    vram_total_bytes: int


@dataclass(frozen=True)
class SystemMemoryReading:
    """The Machine's own RAM, as one total."""

    used_bytes: int
    total_bytes: int


@dataclass(frozen=True)
class Readings:
    """Everything the page shows for one tick."""

    system_memory: SystemMemoryReading
    cards: tuple[CardReading, ...]

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@runtime_checkable
class ReadingsSource(Protocol):
    def read(self) -> Readings:
        """Return a fresh snapshot of System memory and every Card."""
        ...
