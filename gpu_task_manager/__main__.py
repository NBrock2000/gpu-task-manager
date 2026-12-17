"""Run the GPU Task Manager server: ``python -m gpu_task_manager``."""

from __future__ import annotations

import argparse
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .config import SOURCES, load_config
from .readings import ReadingsSource
from .server import make_server
from .simulated import SimulatedReadingsSource

DEFAULT_CONFIG_PATH = Path("config.toml")


def build_server(
    argv: list[str] | None = None, nvml: Any | None = None, meminfo_path: Path | None = None
) -> ThreadingHTTPServer:
    """Build the server from the command line and config file.

    ``nvml`` and ``meminfo_path`` stand in for ``pynvml`` and /proc/meminfo in tests.
    """
    parser = argparse.ArgumentParser(prog="gpu_task_manager", description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH,
                        help="TOML config file (default: ./config.toml; optional)")
    parser.add_argument("--port", type=int, help="port to listen on; overrides the config file")
    parser.add_argument("--source", choices=SOURCES,
                        help="where readings come from; overrides the config file")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    port = args.port if args.port is not None else config.port
    source_name = args.source or config.source
    source: ReadingsSource
    if source_name == "nvml":
        from .nvml import MEMINFO_PATH, NvmlReadingsSource

        source = NvmlReadingsSource(nvml=nvml, meminfo_path=meminfo_path or MEMINFO_PATH)
    else:
        source = SimulatedReadingsSource()
    server = make_server(source, host=config.host, port=port)
    server.source_name = source_name  # type: ignore[attr-defined]  # for the startup line
    return server


def main(argv: list[str] | None = None) -> None:
    server = build_server(argv)
    host, port = server.server_address[:2]
    cards = "real Cards via NVML" if getattr(server, "source_name", "") == "nvml" else "simulated Cards"
    print(f"GPU Task Manager on http://{'localhost' if host == '0.0.0.0' else host}:{port} ({cards})",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
