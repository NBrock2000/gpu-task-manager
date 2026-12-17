"""The real readings source: Cards through NVIDIA's NVML, System memory from /proc/meminfo."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import Any

from .readings import CardReading, Readings, SystemMemoryReading

MEMINFO_PATH = Path("/proc/meminfo")


class NvmlReadingsSource:
    """Reads every Card NVML can see, plus System memory.

    ``nvml`` is the ``pynvml`` module (from the ``nvidia-ml-py`` package); tests
    pass a fake with the same functions.
    """

    def __init__(self, nvml: ModuleType | Any | None = None, meminfo_path: Path = MEMINFO_PATH) -> None:
        if nvml is None:
            import pynvml as nvml
        self._nvml = nvml
        self._meminfo_path = meminfo_path
        nvml.nvmlInit()
        self._handles = [nvml.nvmlDeviceGetHandleByIndex(i) for i in range(nvml.nvmlDeviceGetCount())]
        self._names = [_text(nvml.nvmlDeviceGetName(h)) for h in self._handles]

    def read(self) -> Readings:
        return Readings(
            system_memory=read_system_memory(self._meminfo_path),
            cards=tuple(self._read_card(i, h) for i, h in enumerate(self._handles)),
        )

    def close(self) -> None:
        self._nvml.nvmlShutdown()

    def _read_card(self, index: int, handle: Any) -> CardReading:
        nvml = self._nvml
        memory = self._memory_info(handle)
        return CardReading(
            index=index,
            name=self._names[index],
            utilization_percent=int(nvml.nvmlDeviceGetUtilizationRates(handle).gpu),
            vram_used_bytes=int(memory.used),
            vram_total_bytes=int(memory.total),
        )

    def _memory_info(self, handle: Any) -> Any:
        # The v2 call leaves out memory the driver reserves for itself, which is
        # what nvidia-smi shows as used. Older drivers only have the v1 call.
        nvml = self._nvml
        version = getattr(nvml, "nvmlMemory_v2", None)
        if version is not None:
            try:
                return nvml.nvmlDeviceGetMemoryInfo(handle, version=version)
            except nvml.NVMLError:
                pass
        return nvml.nvmlDeviceGetMemoryInfo(handle)


def _text(value: str | bytes) -> str:
    # Older nvidia-ml-py versions return bytes for names.
    return value.decode() if isinstance(value, bytes) else value


def read_system_memory(path: Path = MEMINFO_PATH) -> SystemMemoryReading:
    """Used = MemTotal - MemAvailable, the same "used" that ``free`` shows."""
    fields: dict[str, int] = {}
    for line in path.read_text(encoding="ascii").splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts:
            fields[key] = int(parts[0]) * 1024  # the kernel reports kB (KiB)
    total = fields["MemTotal"]
    return SystemMemoryReading(used_bytes=total - fields["MemAvailable"], total_bytes=total)
