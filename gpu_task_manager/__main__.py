"""Run the GPU Task Manager server: ``python -m gpu_task_manager``."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .config import NVML_SOURCE, SOURCES, load_config
from .power import PowerLimitError, PowerLimitSetter, SudoHelperPowerLimitSetter
from .power_password import hash_power_password, read_power_password_hash
from .readings import ReadingsSource
from .server import make_server
from .simulated import SimulatedReadingsSource

DEFAULT_CONFIG_PATH = Path("config.toml")
# install.sh writes the power password's hash next to the config file.
POWER_PASSWORD_FILE_NAME = "power-password"
# With simulated Cards and no power password file, this one works, so the whole
# Power limit flow can be tried on any computer. It never touches a real Card.
SIMULATED_POWER_PASSWORD = "power"


def _card_watts(text: str) -> tuple[int, float]:
    """``"1:250"`` -> ``(1, 250.0)``, for --simulate-manual-power-limit."""
    card, sep, watts = text.partition(":")
    try:
        if not sep:
            raise ValueError
        return int(card), float(watts)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected CARD:WATTS such as 1:250, not {text!r}") from None


@dataclass(frozen=True)
class Startup:
    """The built server, and what the startup lines say about it."""

    server: ThreadingHTTPServer
    real_cards: bool
    # Set only when the simulated Cards' built-in power password is in use.
    simulated_power_password: str | None
    read_only: bool = False


def build_server(
    argv: list[str] | None = None, nvml: Any | None = None, proc_root: Path | None = None
) -> ThreadingHTTPServer:
    """Build the server from the command line and config file.

    ``nvml`` and ``proc_root`` stand in for ``pynvml`` and /proc in tests.
    """
    return start_up(argv, nvml, proc_root).server


def start_up(
    argv: list[str] | None = None, nvml: Any | None = None, proc_root: Path | None = None
) -> Startup:
    """``build_server``, also saying what the startup lines need to print."""
    parser = argparse.ArgumentParser(prog="gpu_task_manager", description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH,
                        help="TOML config file (default: ./config.toml; optional)")
    parser.add_argument("--port", type=int, help="port to listen on; overrides the config file")
    parser.add_argument("--source", choices=SOURCES,
                        help="where readings come from; overrides the config file")
    parser.add_argument("--simulate-hot-card", type=int, action="append", default=[], metavar="N",
                        help="make simulated Card N overheat and report Thermal throttle (repeatable)")
    parser.add_argument("--simulate-manual-power-limit", type=_card_watts, action="append", default=[],
                        metavar="N:W",
                        help="pretend `nvidia-smi -i N -pl W` was run by hand: simulated Card N's live "
                             "Power limit is W, its Boot power limit is unchanged (repeatable)")
    parser.add_argument("--read-only", action="store_true", default=None,
                        help="read-only mode: no Power limit setter, no power password, no helper; "
                             "turns read-only on even if the config file doesn't (it can't turn it off)")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    port = args.port if args.port is not None else config.port
    source_name = args.source or config.source
    read_only = args.read_only or config.read_only
    # Read-only mode needs no power password file and never sets up the helper.
    password_hash = None if read_only else read_power_password_hash(args.config.parent / POWER_PASSWORD_FILE_NAME)
    simulated_password = None
    source: ReadingsSource
    setter: PowerLimitSetter | None = None
    if source_name == NVML_SOURCE:
        from .nvml import PROC_ROOT, NvmlReadingsSource

        source = NvmlReadingsSource(nvml=nvml, proc_root=proc_root or PROC_ROOT)
        if not read_only:
            setter = SudoHelperPowerLimitSetter()
    else:
        try:
            simulated = SimulatedReadingsSource(hot_cards=args.simulate_hot_card,
                                                manual_power_limits=dict(args.simulate_manual_power_limit))
        except PowerLimitError as error:
            parser.error(f"--simulate-manual-power-limit: {error}")
        source = simulated
        if not read_only:
            setter = simulated
            if password_hash is None:
                simulated_password = SIMULATED_POWER_PASSWORD
                password_hash = hash_power_password(simulated_password)
    server = make_server(source, host=config.host, port=port,
                         temperature_thresholds=config.temperature_thresholds,
                         power_limit_setter=setter, power_password_hash=password_hash, read_only=read_only,
                         other_machines=config.other_machines, allowed_origins=config.allowed_origins)
    return Startup(server, real_cards=source_name == NVML_SOURCE, simulated_power_password=simulated_password,
                   read_only=read_only)


def main(argv: list[str] | None = None) -> None:
    startup = start_up(argv)
    server = startup.server
    host, port = server.server_address[:2]
    cards = "real Cards via NVML" if startup.real_cards else "simulated Cards"
    if startup.read_only:
        cards += ", read-only"
    print(f"GPU Task Manager on http://{'localhost' if host == '0.0.0.0' else host}:{port} ({cards})",
          flush=True)
    if startup.simulated_power_password:
        print(f"Power password for the simulated Cards: {startup.simulated_power_password}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
