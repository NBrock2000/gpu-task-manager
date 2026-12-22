"""Settings read from an optional TOML config file."""

from __future__ import annotations

import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_PORT = 7070
DEFAULT_HOST = "0.0.0.0"
# Local runs get simulated Cards; install.sh writes source = "nvml" on the Machine.
SIMULATED_SOURCE = "simulated"
NVML_SOURCE = "nvml"
DEFAULT_SOURCE = SIMULATED_SOURCE
SOURCES = (SIMULATED_SOURCE, NVML_SOURCE)


@dataclass(frozen=True)
class Threshold:
    """A temperature turns amber at ``amber_c`` and red at ``red_c`` (°C, inclusive)."""

    amber_c: int
    red_c: int


DEFAULT_GPU_THRESHOLD = Threshold(amber_c=75, red_c=85)
DEFAULT_VRAM_THRESHOLD = Threshold(amber_c=85, red_c=95)


@dataclass(frozen=True)
class TemperatureThresholds:
    """Where the page colors GPU and VRAM temperatures amber and red."""

    gpu: Threshold = DEFAULT_GPU_THRESHOLD
    vram: Threshold = DEFAULT_VRAM_THRESHOLD

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Config:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    source: str = DEFAULT_SOURCE
    # Read-only mode: no Power limit setter, no power password, no helper. For installs
    # that can't change Power limits, such as a Docker container on a rented pod.
    read_only: bool = False
    temperature_thresholds: TemperatureThresholds = field(default_factory=TemperatureThresholds)


def _threshold(table: dict[str, Any], default: Threshold) -> Threshold:
    return Threshold(
        amber_c=int(table.get("amber_c", default.amber_c)),
        red_c=int(table.get("red_c", default.red_c)),
    )


def load_config(path: Path) -> Config:
    """Read ``path`` if it exists; any setting it leaves out keeps its default."""
    if not path.is_file():
        return Config()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    source = str(data.get("source", DEFAULT_SOURCE))
    if source not in SOURCES:
        raise ValueError(f"{path}: source must be one of {', '.join(SOURCES)}, not {source!r}")
    read_only = data.get("read_only", False)
    if not isinstance(read_only, bool):
        raise ValueError(f"{path}: read_only must be true or false, not {read_only!r}")
    temperature = data.get("temperature", {})
    return Config(
        host=str(data.get("host", DEFAULT_HOST)),
        port=int(data.get("port", DEFAULT_PORT)),
        source=source,
        read_only=read_only,
        temperature_thresholds=TemperatureThresholds(
            gpu=_threshold(temperature.get("gpu", {}), DEFAULT_GPU_THRESHOLD),
            vram=_threshold(temperature.get("vram", {}), DEFAULT_VRAM_THRESHOLD),
        ),
    )
