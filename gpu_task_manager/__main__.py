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
    argv: list[str] | None = None, nvml: Any | None = None, proc_root: Path | None = None
) -> ThreadingHTTPServer:
    """Build the server from the command line and config file.

    ``nvml`` and ``proc_root`` stand in for ``pynvml`` and /proc in tests.
    """
    parser = argparse.ArgumentParser(prog="gpu_task_manager", description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH,
                        help="TOML config file (default: ./config.toml; optional)")
    parser.add_argument("--port", type=int, help="port to listen on; overrides the config file")
    parser.add_argument("--source", choices=SOURCES,
                        help="where readings come from; overrides the config file")
    parser.add_argument("--simulate-hot-card", type=int, action="append", default=[], metavar="N",
                        help="make simulated Card N overheat and report Thermal throttle (repeatable)")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    port = args.port if args.port is not None else config.port
    source_name = args.source or config.source
    source: ReadingsSource
    if source_name == "nvml":
        from .nvml import PROC_ROOT, NvmlReadingsSource

        source = NvmlReadingsSource(nvml=nvml, proc_root=proc_root or PROC_ROOT)
    else:
        source = SimulatedReadingsSource(hot_cards=args.simulate_hot_card)
    server = make_server(source, host=config.host, port=port,
                         temperature_thresholds=config.temperature_thresholds)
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
