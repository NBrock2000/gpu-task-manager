"""The real readings source: Cards through NVIDIA's NVML, everything else from /proc.

Cards, their VRAM and their GPU Processes come from NVML (the ``pynvml`` module
of the ``nvidia-ml-py`` package). A GPU Process's name, command line and Linux
user come from /proc; System memory from /proc/meminfo; each Card's Boot power limit
from gpu-power-limit.service.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

from .boot_power_limit import UNIT_PATH as BOOT_UNIT_PATH
from .boot_power_limit import read_boot_power_limits
from .readings import CardReading, GpuProcessReading, Readings, SystemMemoryReading

PROC_ROOT = Path("/proc")
PASSWD_PATH = Path("/etc/passwd")
MEMINFO_PATH = PROC_ROOT / "meminfo"

# NVML field value types -> which member of the value union holds the number.
_VALUE_MEMBERS = {0: "dVal", 1: "uiVal", 2: "ulVal", 3: "ullVal", 4: "sllVal", 5: "siVal", 6: "usVal"}

# Compute % counts only NVIDIA samples from the last second; older means "n/a".
SAMPLE_WINDOW_US = 1_000_000
UNKNOWN = "?"


class NvmlReadingsSource:
    """Reads every Card NVML can see, its GPU Processes, and System memory.

    ``nvml`` is the ``pynvml`` module; tests pass a fake with the same functions,
    a folder shaped like /proc, a passwd file and a fixed clock.
    """

    def __init__(
        self,
        nvml: ModuleType | Any | None = None,
        proc_root: Path = PROC_ROOT,
        passwd_path: Path = PASSWD_PATH,
        clock: Callable[[], float] = time.time,
        boot_unit_path: Path = BOOT_UNIT_PATH,
    ) -> None:
        if nvml is None:
            import pynvml as nvml
        self._nvml = nvml
        self._proc_root = proc_root
        self._passwd_path = passwd_path
        self._clock = clock
        self._boot_unit_path = boot_unit_path
        nvml.nvmlInit()
        self._handles = [nvml.nvmlDeviceGetHandleByIndex(i) for i in range(nvml.nvmlDeviceGetCount())]
        self._names = [_text(nvml.nvmlDeviceGetName(h)) for h in self._handles]

    def read(self) -> Readings:
        users = _read_users(self._passwd_path)
        boot_limits = read_boot_power_limits(self._boot_unit_path, len(self._handles))
        return Readings(
            system_memory=read_system_memory(self._proc_root / "meminfo"),
            cards=tuple(self._read_card(i, h, users, boot_limits[i]) for i, h in enumerate(self._handles)),
        )

    def close(self) -> None:
        self._nvml.nvmlShutdown()

    def _read_card(self, index: int, handle: Any, users: dict[int, str],
                   boot_power_limit_watts: float | None) -> CardReading:
        nvml = self._nvml
        memory = self._memory_info(handle)
        power_min_mw, power_max_mw = nvml.nvmlDeviceGetPowerManagementLimitConstraints(handle)
        return CardReading(
            index=index,
            name=self._names[index],
            utilization_percent=int(nvml.nvmlDeviceGetUtilizationRates(handle).gpu),
            vram_used_bytes=int(memory.used),
            vram_total_bytes=int(memory.total),
            gpu_temperature_c=int(nvml.nvmlDeviceGetTemperature(handle, nvml.NVML_TEMPERATURE_GPU)),
            vram_temperature_c=self._vram_temperature(handle),
            # NVML speaks milliwatts; nvidia-smi shows watts.
            power_draw_watts=round(nvml.nvmlDeviceGetPowerUsage(handle) / 1000, 1),
            # The management limit is what `nvidia-smi -pl` sets ("Current Power Limit").
            power_limit_watts=round(nvml.nvmlDeviceGetPowerManagementLimit(handle) / 1000, 1),
            power_limit_min_watts=round(power_min_mw / 1000, 1),
            power_limit_max_watts=round(power_max_mw / 1000, 1),
            boot_power_limit_watts=boot_power_limit_watts,
            sm_clock_mhz=int(nvml.nvmlDeviceGetClockInfo(handle, nvml.NVML_CLOCK_SM)),
            memory_clock_mhz=int(nvml.nvmlDeviceGetClockInfo(handle, nvml.NVML_CLOCK_MEM)),
            thermal_throttle=self._thermal_throttle(handle),
            processes=self._read_processes(handle, users),
        )

    def _vram_temperature(self, handle: Any) -> int:
        """HBM temperature (nvidia-smi's "Memory Current Temp"); 0 if the Card doesn't report it."""
        nvml = self._nvml
        (field,) = nvml.nvmlDeviceGetFieldValues(handle, [nvml.NVML_FI_DEV_MEMORY_TEMP])
        if field.nvmlReturn != nvml.NVML_SUCCESS:
            return 0
        return int(getattr(field.value, _VALUE_MEMBERS.get(field.valueType, "uiVal")))

    def _thermal_throttle(self, handle: Any) -> bool:
        """Only thermal slowdown counts; the Power limit (SwPowerCap) and the
        ambiguous HwSlowdown (thermal or external power brake) do not."""
        nvml = self._nvml
        # nvidia-ml-py renamed "throttle reasons" to "clocks event reasons".
        get_reasons = getattr(nvml, "nvmlDeviceGetCurrentClocksEventReasons", None)             or nvml.nvmlDeviceGetCurrentClocksThrottleReasons
        thermal = nvml.nvmlClocksEventReasonSwThermalSlowdown | nvml.nvmlClocksEventReasonHwThermalSlowdown
        return bool(get_reasons(handle) & thermal)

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

    def _read_processes(self, handle: Any, users: dict[int, str]) -> tuple[GpuProcessReading, ...]:
        nvml = self._nvml
        # Like nvidia-smi, list compute and graphics processes; a process that is
        # both appears once.
        vram_by_pid: dict[int, int] = {}
        for process in [
            *nvml.nvmlDeviceGetComputeRunningProcesses(handle),
            *nvml.nvmlDeviceGetGraphicsRunningProcesses(handle),
        ]:
            # usedGpuMemory is None when NVIDIA can't say.
            vram_by_pid.setdefault(int(process.pid), int(process.usedGpuMemory or 0))
        if not vram_by_pid:
            return ()
        compute = self._compute_percents(handle)
        return tuple(
            self._describe(pid, vram, compute.get(pid), users) for pid, vram in vram_by_pid.items()
        )

    def _compute_percents(self, handle: Any) -> dict[int, int]:
        """Each process's newest SM utilization sample from the last second."""
        nvml = self._nvml
        since = int(self._clock() * 1_000_000) - SAMPLE_WINDOW_US
        try:
            samples = nvml.nvmlDeviceGetProcessUtilization(handle, max(0, since))
        except nvml.NVMLError:
            return {}  # NVIDIA had no samples for this window
        newest: dict[int, Any] = {}
        for sample in samples:
            pid = int(sample.pid)
            if sample.timeStamp > since and (pid not in newest or sample.timeStamp > newest[pid].timeStamp):
                newest[pid] = sample
        return {pid: max(0, min(100, int(s.smUtil))) for pid, s in newest.items()}

    def _describe(self, pid: int, vram: int, compute: int | None, users: dict[int, str]) -> GpuProcessReading:
        folder = self._proc_root / str(pid)
        try:
            name = (folder / "comm").read_text(encoding="utf-8", errors="replace").strip()
            raw = (folder / "cmdline").read_bytes()
            uid = _uid_from_status((folder / "status").read_text(encoding="utf-8", errors="replace"))
        except OSError:
            # The process ended between NVML's answer and this read, or /proc hides it.
            return GpuProcessReading(pid=pid, name=UNKNOWN, command_line="", user=UNKNOWN,
                                     vram_used_bytes=vram, compute_percent=compute)
        command_line = raw.rstrip(b"\0").replace(b"\0", b" ").decode("utf-8", errors="replace") or name
        user = users.get(uid, str(uid)) if uid is not None else UNKNOWN
        return GpuProcessReading(pid=pid, name=name, command_line=command_line, user=user,
                                 vram_used_bytes=vram, compute_percent=compute)


def _text(value: str | bytes) -> str:
    # Older nvidia-ml-py versions return bytes for names.
    return value.decode() if isinstance(value, bytes) else value


def _uid_from_status(status: str) -> int | None:
    for line in status.splitlines():
        if line.startswith("Uid:"):
            return int(line.split()[1])  # real uid
    return None


def _read_users(path: Path) -> dict[int, str]:
    """uid -> user name from a passwd file."""
    users: dict[int, str] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return users
    for line in lines:
        fields = line.split(":")
        if len(fields) >= 3 and fields[2].isdigit():
            users.setdefault(int(fields[2]), fields[0])
    return users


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
