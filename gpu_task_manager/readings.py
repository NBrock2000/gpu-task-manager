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
class GpuProcessReading:
    """One GPU Process as seen on one Card.

    A process using two Cards appears once in each Card's ``processes``, each
    with that Card's own VRAM. ``compute_percent`` is None when NVIDIA reported
    no utilization sample for the process this second.
    """

    pid: int
    name: str
    command_line: str
    user: str
    vram_used_bytes: int
    compute_percent: int | None


@dataclass(frozen=True)
class CardReading:
    """One Card at one moment."""

    index: int
    name: str
    utilization_percent: int
    vram_used_bytes: int
    vram_total_bytes: int
    gpu_temperature_c: int
    vram_temperature_c: int | None
    """None if the Card doesn't report it (some GDDR Cards have no memory sensor)."""
    power_draw_watts: float
    power_limit_watts: float
    """The live Power limit."""
    power_limit_min_watts: float
    """Lowest Power limit this Card supports."""
    power_limit_max_watts: float
    """Highest Power limit this Card supports."""
    boot_power_limit_watts: float | None
    """The Power limit the Card gets when the Machine starts; None if unknown."""
    sm_clock_mhz: int
    memory_clock_mhz: int
    thermal_throttle: bool
    """True only while the Card is slowing down because it is too hot (never for the Power limit)."""
    processes: tuple[GpuProcessReading, ...] = ()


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
