"""A stand-in for the ``pynvml`` module (nvidia-ml-py), with the same function names.

Only the calls the app makes are here. Each fake Card is a ``FakeCard``; change
its fields between reads to simulate a Card changing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace

GIB = 1024**3

# Same values as the real module's constants.
nvmlMemory_v2 = 33554472
NVML_TEMPERATURE_GPU = 0
NVML_CLOCK_SM = 1
NVML_CLOCK_MEM = 2
NVML_FI_DEV_MEMORY_TEMP = 82
NVML_VALUE_TYPE_UNSIGNED_INT = 1
NVML_SUCCESS = 0
NVML_ERROR_NOT_SUPPORTED = 3
nvmlClocksEventReasonGpuIdle = 0x1
nvmlClocksEventReasonSwPowerCap = 0x4
nvmlClocksEventReasonHwSlowdown = 0x8
nvmlClocksEventReasonSwThermalSlowdown = 0x20
nvmlClocksEventReasonHwThermalSlowdown = 0x40
nvmlClocksEventReasonHwPowerBrakeSlowdown = 0x80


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
    gpu_temperature_c: int = 40
    memory_temperature_c: int | None = 42  # None: the Card doesn't report it
    power_usage_mw: int = 50_000
    power_limit_mw: int = 180_000
    power_limit_min_mw: int = 150_000
    power_limit_max_mw: int = 300_000
    sm_clock_mhz: int = 1530
    memory_clock_mhz: int = 877
    clocks_event_reasons: int = 0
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
            nvmlDeviceGetUtilizationRates=lambda h: SimpleNamespace(gpu=self._card(h).utilization_gpu, memory=0),
            nvmlDeviceGetMemoryInfo=self._memory,
            NVML_TEMPERATURE_GPU=NVML_TEMPERATURE_GPU,
            NVML_CLOCK_SM=NVML_CLOCK_SM,
            NVML_CLOCK_MEM=NVML_CLOCK_MEM,
            NVML_FI_DEV_MEMORY_TEMP=NVML_FI_DEV_MEMORY_TEMP,
            NVML_SUCCESS=NVML_SUCCESS,
            nvmlClocksEventReasonSwThermalSlowdown=nvmlClocksEventReasonSwThermalSlowdown,
            nvmlClocksEventReasonHwThermalSlowdown=nvmlClocksEventReasonHwThermalSlowdown,
            nvmlDeviceGetTemperature=self._temperature,
            nvmlDeviceGetFieldValues=self._field_values,
            nvmlDeviceGetPowerUsage=lambda h: self._card(h).power_usage_mw,
            nvmlDeviceGetPowerManagementLimit=lambda h: self._card(h).power_limit_mw,
            nvmlDeviceGetPowerManagementLimitConstraints=lambda h: [
                self._card(h).power_limit_min_mw,
                self._card(h).power_limit_max_mw,
            ],
            nvmlDeviceGetClockInfo=self._clock,
            nvmlDeviceGetCurrentClocksEventReasons=lambda h: self._card(h).clocks_event_reasons,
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

    def _temperature(self, handle: tuple[str, int], sensor: int) -> int:
        if sensor != NVML_TEMPERATURE_GPU:
            raise NVMLError("invalid sensor")
        return self._card(handle).gpu_temperature_c

    def _clock(self, handle: tuple[str, int], clock_type: int) -> int:
        card = self._card(handle)
        return {NVML_CLOCK_SM: card.sm_clock_mhz, NVML_CLOCK_MEM: card.memory_clock_mhz}[clock_type]

    def _field_values(self, handle: tuple[str, int], field_ids: list[int]) -> list[SimpleNamespace]:
        card = self._card(handle)
        values = []
        for field_id in field_ids:
            value = card.memory_temperature_c if field_id == NVML_FI_DEV_MEMORY_TEMP else None
            values.append(
                SimpleNamespace(
                    fieldId=field_id,
                    nvmlReturn=NVML_ERROR_NOT_SUPPORTED if value is None else NVML_SUCCESS,
                    valueType=NVML_VALUE_TYPE_UNSIGNED_INT,
                    value=SimpleNamespace(dVal=0.0, uiVal=value or 0, ulVal=0, ullVal=0, sllVal=0, siVal=0, usVal=0),
                )
            )
        return values
