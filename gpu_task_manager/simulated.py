"""A pretend Machine with two V100 Cards, for tests and local runs."""

from __future__ import annotations

import random
from collections.abc import Iterable, Mapping

from .power import PowerLimitError
from .readings import CardReading, GpuProcessReading, Readings, SystemMemoryReading

GIB = 1024**3
CARD_NAME = "Tesla V100-SXM2-32GB"
CARD_VRAM_BYTES = 32 * GIB
SYSTEM_MEMORY_BYTES = 64 * GIB

POWER_LIMIT_WATTS = 180.0
POWER_LIMIT_MIN_WATTS = 150.0
POWER_LIMIT_MAX_WATTS = 300.0
IDLE_POWER_WATTS = 40.0
FULL_LOAD_POWER_WATTS = 260.0

SM_CLOCK_IDLE_MHZ = 135
SM_CLOCK_BOOST_MHZ = 1530
SM_CLOCK_POWER_CAPPED_MHZ = 1290
SM_CLOCK_THERMAL_MHZ = 945
MEMORY_CLOCK_MHZ = 877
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
    """Readings that drift a little on every ``read()``, like a busy Machine.

    Cards listed in ``hot_cards`` overheat: GPU and VRAM temperatures sit above
    the default red thresholds and the Card reports Thermal throttle. Busy Cards
    that aren't hot regularly hit their Power limit, which is not Thermal throttle.
    """

    def __init__(
        self,
        card_count: int = 2,
        seed: int | None = None,
        hot_cards: Iterable[int] = (),
        manual_power_limits: Mapping[int, float] | None = None,
    ) -> None:
        """``manual_power_limits`` ({Card: watts}) pretends someone ran ``nvidia-smi -pl``
        by hand: it changes only those Cards' live Power limit, not their Boot power limit."""
        self._rng = random.Random(seed)
        self._hot = set(hot_cards)
        self._utilization = [self._rng.uniform(20, 80) for _ in range(card_count)]
        self._vram_fraction = [self._rng.uniform(0.2, 0.7) for _ in range(card_count)]
        self._temperature = [self._rng.uniform(40, 60) for _ in range(card_count)]
        self._system_fraction = self._rng.uniform(0.2, 0.5)
        self._boot_power_limit = [POWER_LIMIT_WATTS] * card_count
        self._power_limit = list(self._boot_power_limit)
        for index, watts in (manual_power_limits or {}).items():
            self._check_power_limit(index, watts)
            self._power_limit[index] = float(watts)

    def set_power_limit(self, card_index: int, watts: int) -> None:
        """Change a simulated Card's live and Boot power limit (the ``PowerLimitSetter`` for local runs)."""
        self._check_power_limit(card_index, watts)
        self._power_limit[card_index] = float(watts)
        self._boot_power_limit[card_index] = float(watts)

    def _check_power_limit(self, card_index: int, watts: float) -> None:
        if not 0 <= card_index < len(self._power_limit):
            raise PowerLimitError(f"There is no Card {card_index} on this Machine.")
        if not POWER_LIMIT_MIN_WATTS <= watts <= POWER_LIMIT_MAX_WATTS:
            raise PowerLimitError(
                f"Card {card_index}'s Power limit must be between {POWER_LIMIT_MIN_WATTS:g} and "
                f"{POWER_LIMIT_MAX_WATTS:g} W, not {watts:g} W."
            )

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
        # Temperature follows load: about 35 °C idle, about 70 °C flat out.
        self._temperature = [
            _clamp(t + (35 + u * 0.35 - t) * 0.25 + rng.uniform(-1, 1), 25, 74)
            for t, u in zip(self._temperature, self._utilization)
        ]

        cards = tuple(self._card(i) for i in range(len(self._utilization)))
        return Readings(
            system_memory=SystemMemoryReading(
                used_bytes=round(self._system_fraction * SYSTEM_MEMORY_BYTES),
                total_bytes=SYSTEM_MEMORY_BYTES,
            ),
            cards=cards,
        )

    def _card(self, index: int) -> CardReading:
        rng = self._rng
        utilization = self._utilization[index]
        hot = index in self._hot
        if hot:
            gpu_temperature = round(rng.uniform(86, 92))
            vram_temperature = round(rng.uniform(96, 99))
        else:
            gpu_temperature = round(self._temperature[index])
            vram_temperature = min(84, gpu_temperature + rng.randint(2, 4))

        wanted_power = IDLE_POWER_WATTS + (FULL_LOAD_POWER_WATTS - IDLE_POWER_WATTS) * utilization / 100
        power_limit = self._power_limit[index]
        power_capped = wanted_power >= power_limit
        power_draw = round(min(wanted_power, power_limit) * rng.uniform(0.97, 1.0), 1)

        if hot:
            sm_clock = SM_CLOCK_THERMAL_MHZ
        elif utilization < 2:
            sm_clock = SM_CLOCK_IDLE_MHZ
        elif power_capped:
            sm_clock = SM_CLOCK_POWER_CAPPED_MHZ
        else:
            sm_clock = SM_CLOCK_BOOST_MHZ

        vram_used = round(self._vram_fraction[index] * CARD_VRAM_BYTES)
        return CardReading(
            index=index,
            name=CARD_NAME,
            utilization_percent=round(utilization),
            vram_used_bytes=vram_used,
            vram_total_bytes=CARD_VRAM_BYTES,
            gpu_temperature_c=gpu_temperature,
            vram_temperature_c=vram_temperature,
            power_draw_watts=max(power_draw, 1.0),
            power_limit_watts=power_limit,
            power_limit_min_watts=POWER_LIMIT_MIN_WATTS,
            power_limit_max_watts=POWER_LIMIT_MAX_WATTS,
            boot_power_limit_watts=self._boot_power_limit[index],
            sm_clock_mhz=sm_clock,
            memory_clock_mhz=MEMORY_CLOCK_MHZ,
            thermal_throttle=hot,
            processes=self._processes(index, vram_used),
        )
