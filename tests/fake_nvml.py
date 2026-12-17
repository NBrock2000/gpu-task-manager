"""A stand-in for the ``pynvml`` module (nvidia-ml-py), with the same function names.

Only the calls the app makes are here. Each fake Card is a ``FakeCard``; change
its fields between reads to simulate a Card changing.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

GIB = 1024**3

nvmlMemory_v2 = 33554472  # same value as the real constant


class NVMLError(Exception):
    pass


@dataclass
class FakeCard:
    name: str = "Tesla V100-SXM2-32GB"
    utilization_gpu: int = 0
    vram_total: int = 32 * GIB
    vram_used: int = 0
    # NVML's v1 memory call counts memory the driver reserves as "used";
    # v2 (what nvidia-smi shows) does not.
    vram_reserved: int = 0
    supports_memory_v2: bool = True


class FakeNvml:
    """Call ``FakeNvml(cards).module()`` to get something that looks like ``pynvml``."""

    def __init__(self, cards: list[FakeCard]) -> None:
        self.cards = cards
        self.initialized = False
        self.init_count = 0

    def module(self) -> SimpleNamespace:
        return SimpleNamespace(
            NVMLError=NVMLError,
            nvmlMemory_v2=nvmlMemory_v2,
            nvmlInit=self._init,
            nvmlShutdown=self._shutdown,
            nvmlDeviceGetCount=lambda: self._check() or len(self.cards),
            nvmlDeviceGetHandleByIndex=self._handle,
            nvmlDeviceGetName=lambda h: self._card(h).name,
            nvmlDeviceGetUtilizationRates=lambda h: SimpleNamespace(
                gpu=self._card(h).utilization_gpu, memory=0
            ),
            nvmlDeviceGetMemoryInfo=self._memory,
        )

    def _init(self) -> None:
        self.initialized = True
        self.init_count += 1

    def _shutdown(self) -> None:
        self._check()
        self.initialized = False

    def _check(self) -> None:
        if not self.initialized:
            raise NVMLError("NVML not initialized")

    def _handle(self, index: int) -> tuple[str, int]:
        self._check()
        if not 0 <= index < len(self.cards):
            raise NVMLError("invalid index")
        return ("handle", index)

    def _card(self, handle: tuple[str, int]) -> FakeCard:
        self._check()
        return self.cards[handle[1]]

    def _memory(self, handle: tuple[str, int], version: int | None = None) -> SimpleNamespace:
        card = self._card(handle)
        if version:
            if version != nvmlMemory_v2 or not card.supports_memory_v2:
                raise NVMLError("not supported")
            return SimpleNamespace(
                total=card.vram_total,
                used=card.vram_used,
                free=card.vram_total - card.vram_used - card.vram_reserved,
                reserved=card.vram_reserved,
            )
        return SimpleNamespace(
            total=card.vram_total,
            used=card.vram_used + card.vram_reserved,
            free=card.vram_total - card.vram_used - card.vram_reserved,
        )
