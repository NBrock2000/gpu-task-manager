"""A stand-in for the ``pynvml`` module (nvidia-ml-py), with the same function names.

Only the calls the app makes are here. Each fake Card is a ``FakeCard``; change
its fields between reads to simulate a Card changing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
    processes: list[FakeProcess] = field(default_factory=list)
    # Per-process utilization samples NVIDIA keeps: (pid, sm %, timestamp in microseconds).
    samples: list[tuple[int, int, int]] = field(default_factory=list)


@dataclass
class FakeProcess:
    pid: int
    # None when NVIDIA can't say (the real module turns "not available" into None).
    used_gpu_memory: int | None = 0
    graphics: bool = False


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
            nvmlDeviceGetComputeRunningProcesses=lambda h: self._processes(h, graphics=False),
            nvmlDeviceGetGraphicsRunningProcesses=lambda h: self._processes(h, graphics=True),
            nvmlDeviceGetProcessUtilization=self._process_utilization,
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

    def _processes(self, handle: tuple[str, int], graphics: bool) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(pid=p.pid, usedGpuMemory=p.used_gpu_memory)
            for p in self._card(handle).processes
            if p.graphics == graphics
        ]

    def _process_utilization(self, handle: tuple[str, int], timeStamp: int) -> list[SimpleNamespace]:  # noqa: N803
        samples = [
            SimpleNamespace(pid=pid, smUtil=sm, memUtil=0, encUtil=0, decUtil=0, timeStamp=ts)
            for pid, sm, ts in self._card(handle).samples
            if ts > timeStamp
        ]
        if not samples:
            # The real module raises here when NVIDIA has no samples to give.
            raise NVMLError("no samples")
        return samples
