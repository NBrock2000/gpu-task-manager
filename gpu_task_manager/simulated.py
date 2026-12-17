"""A pretend Machine with two V100 Cards, for tests and local runs."""

from __future__ import annotations

import random

from .readings import CardReading, GpuProcessReading, Readings, SystemMemoryReading

GIB = 1024**3
CARD_NAME = "Tesla V100-SXM2-32GB"
CARD_VRAM_BYTES = 32 * GIB
SYSTEM_MEMORY_BYTES = 64 * GIB

# Example GPU Processes: (pid, name, user, command line, {card index: share of
# that Card's used VRAM}, typical compute %, often unreported by NVIDIA).
# vllm (39110) uses both Cards.
EXAMPLE_PROCESSES = (
    (41822, "python3", "nathan", "python3 train.py --model llama-3-8b --lora --batch-size 8", {0: 0.8}, 74, False),
    (
        39110,
        "vllm",
        "nathan",
        "/opt/venv/bin/python -m vllm.entrypoints.openai.api_server --model Qwen2.5-14B --tensor-parallel-size 2",
        {0: 0.15, 1: 0.6},
        24,
        False,
    ),
    (
        40377,
        "ollama",
        "ollama",
        "/usr/local/bin/ollama runner --model /usr/share/ollama/.ollama/models/blobs/sha256-6a0746a1 --ctx-size 8192",
        {1: 0.25},
        9,
        False,
    ),
    (
        42015,
        "python3",
        "nathan",
        "python3 -m ipykernel_launcher -f /run/user/1000/jupyter/runtime/kernel-7c1e.json",
        {1: 0.1},
        3,
        True,
    ),
)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class SimulatedReadingsSource:
    """Readings that drift a little on every ``read()``, like a busy Machine."""

    def __init__(self, card_count: int = 2, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._utilization = [self._rng.uniform(20, 80) for _ in range(card_count)]
        self._vram_fraction = [self._rng.uniform(0.2, 0.7) for _ in range(card_count)]
        self._system_fraction = self._rng.uniform(0.2, 0.5)

    def _processes(self, card_index: int, card_vram_used: int) -> tuple[GpuProcessReading, ...]:
        rng = self._rng
        processes = []
        for pid, name, user, command_line, shares, compute, coarse in EXAMPLE_PROCESSES:
            if card_index not in shares:
                continue
            unreported = coarse and rng.random() < 0.5
            processes.append(
                GpuProcessReading(
                    pid=pid,
                    name=name,
                    command_line=command_line,
                    user=user,
                    vram_used_bytes=max(1, round(shares[card_index] * card_vram_used)),
                    compute_percent=None if unreported else round(_clamp(compute + rng.uniform(-7, 7), 0, 100)),
                )
            )
        return tuple(processes)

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
                processes=self._processes(i, round(f * CARD_VRAM_BYTES)),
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
