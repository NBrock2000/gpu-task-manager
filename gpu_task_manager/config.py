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
class OtherMachine:
    """Another Machine whose install the page's browser reads directly, e.g. the RunPod pod."""

    name: str
    # Where that install answers, such as "http://gpu-bridge-pod:7070" (no trailing slash).
    address: str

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
    # Other Machines the page also shows; the browser fetches their readings itself.
    other_machines: tuple[OtherMachine, ...] = ()
    # Page addresses (origins) allowed to read this install's readings and history from a
    # browser (CORS), such as "http://llm-server:7070" for an install that is an other Machine.
    allowed_origins: tuple[str, ...] = ()


def _threshold(table: dict[str, Any], default: Threshold) -> Threshold:
    return Threshold(
        amber_c=int(table.get("amber_c", default.amber_c)),
        red_c=int(table.get("red_c", default.red_c)),
    )


def _web_address(value: object) -> str | None:
    """``"http://pod:7070/"`` -> ``"http://pod:7070"``; None if it isn't an http(s) address."""
    if not isinstance(value, str) or not value.startswith(("http://", "https://")):
        return None
    return value.rstrip("/")


def _other_machines(path: Path, table: object) -> tuple[OtherMachine, ...]:
    if not isinstance(table, dict):
        raise ValueError(
            f'{path}: other_machines must be a table of names and addresses, such as Pod = "http://pod:7070"'
        )
    machines = []
    for name, value in table.items():
        address = _web_address(value)
        if address is None:
            raise ValueError(f"{path}: other_machines.{name} must be an http:// or https:// address, not {value!r}")
        machines.append(OtherMachine(name=name, address=address))
    return tuple(machines)


def _allowed_origins(path: Path, value: object) -> tuple[str, ...]:
    origins = [_web_address(item) for item in value] if isinstance(value, list) else [None]
    if None in origins:
        raise ValueError(
            f'{path}: allowed_origins must be a list of addresses such as ["http://llm-server:7070"], not {value!r}'
        )
    return tuple(origin for origin in origins if origin is not None)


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
        other_machines=_other_machines(path, data.get("other_machines", {})),
        allowed_origins=_allowed_origins(path, data.get("allowed_origins", [])),
    )
