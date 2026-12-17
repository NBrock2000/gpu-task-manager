"""Run the GPU Task Manager server: ``python -m gpu_task_manager``."""

from __future__ import annotations

import argparse
from http.server import ThreadingHTTPServer
from pathlib import Path

from .config import load_config
from .server import make_server
from .simulated import SimulatedReadingsSource

DEFAULT_CONFIG_PATH = Path("config.toml")


def build_server(argv: list[str] | None = None) -> ThreadingHTTPServer:
    parser = argparse.ArgumentParser(prog="gpu_task_manager", description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH,
                        help="TOML config file (default: ./config.toml; optional)")
    parser.add_argument("--port", type=int, help="port to listen on; overrides the config file")
    parser.add_argument("--simulate-hot-card", type=int, action="append", default=[], metavar="N",
                        help="make simulated Card N overheat and report Thermal throttle (repeatable)")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    port = args.port if args.port is not None else config.port
    # Only the simulated Cards exist so far; the NVML readings source arrives with install on the Machine.
    source = SimulatedReadingsSource(hot_cards=args.simulate_hot_card)
    return make_server(source, host=config.host, port=port, temperature_thresholds=config.temperature_thresholds)


def main(argv: list[str] | None = None) -> None:
    server = build_server(argv)
    host, port = server.server_address[:2]
    print(f"GPU Task Manager on http://{'localhost' if host == '0.0.0.0' else host}:{port} (simulated Cards)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
