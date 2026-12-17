"""A pretend Machine with two V100 Cards, for tests and local runs."""

from __future__ import annotations

import random

from .readings import CardReading, Readings, SystemMemoryReading

GIB = 1024**3
CARD_NAME = "Tesla V100-SXM2-32GB"
CARD_VRAM_BYTES = 32 * GIB
SYSTEM_MEMORY_BYTES = 64 * GIB


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class SimulatedReadingsSource:
    """Readings that drift a little on every ``read()``, like a busy Machine."""

    def __init__(self, card_count: int = 2, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._utilization = [self._rng.uniform(20, 80) for _ in range(card_count)]
        self._vram_fraction = [self._rng.uniform(0.2, 0.7) for _ in range(card_count)]
        self._system_fraction = self._rng.uniform(0.2, 0.5)

    def read(self) -> Readings:
        rng = self._rng
        self._utilization = [_clamp(u + rng.uniform(-12, 12), 0, 100) for u in self._utilization]
        self._vram_fraction = [_clamp(f + rng.uniform(-0.03, 0.03), 0, 1) for f in self._vram_fraction]
        self._system_fraction = _clamp(self._system_fraction + rng.uniform(-0.01, 0.01), 0.05, 1)

        cards = tuple(
            CardReading(
                index=i,
                name=CARD_NAME,
                utilization_percent=round(u),
                vram_used_bytes=round(f * CARD_VRAM_BYTES),
                vram_total_bytes=CARD_VRAM_BYTES,
            )
            for i, (u, f) in enumerate(zip(self._utilization, self._vram_fraction))
        )
        return Readings(
            system_memory=SystemMemoryReading(
                used_bytes=round(self._system_fraction * SYSTEM_MEMORY_BYTES),
                total_bytes=SYSTEM_MEMORY_BYTES,
            ),
            cards=cards,
        )
