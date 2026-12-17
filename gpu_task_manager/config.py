"""Settings read from an optional TOML config file."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PORT = 7070
DEFAULT_HOST = "0.0.0.0"


@dataclass(frozen=True)
class Config:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT


def load_config(path: Path) -> Config:
    """Read ``path`` if it exists; any setting it leaves out keeps its default."""
    if not path.is_file():
        return Config()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return Config(
        host=str(data.get("host", DEFAULT_HOST)),
        port=int(data.get("port", DEFAULT_PORT)),
    )
