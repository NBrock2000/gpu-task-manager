"""Each Card's Boot power limit, read from gpu-power-limit.service.

The web service only reads the file (it is world-readable); the root-only helper
(helper/set_power_limit.py) is what edits it. The helper may import nothing from
the app, so it carries its own copy of these rules; keep the two in step (both are
tested with the same unit file shapes).
"""

from __future__ import annotations

import re
from pathlib import Path

UNIT_PATH = Path("/etc/systemd/system/gpu-power-limit.service")

# A plain ExecStart=nvidia-smi line setting every Card ("-pl W") or one ("-i N -pl W").
_POWER_LIMIT_LINE = re.compile(
    r"ExecStart=-?(?:/[A-Za-z0-9_./-]*/)?nvidia-smi"
    r" +(?:-i +(?P<card>0|[1-9][0-9]{0,2}) +)?-pl +(?P<watts>[1-9][0-9]{0,4}(?:\.[0-9]+)?) *\Z",
    re.ASCII,
)


def read_boot_power_limits(unit_path: Path, card_count: int) -> tuple[float | None, ...]:
    """Each Card's Boot power limit in watts, by Card index; None where it is unknown.

    Unknown means the file is missing or unreadable, sets no limit for that Card,
    or has a Power limit line in a shape the helper would not edit either, or has
    several ExecStart= lines without Type=oneshot, which systemd refuses to load
    (then no Card's value is trusted).
    """
    unknown: tuple[float | None, ...] = (None,) * card_count
    try:
        text = unit_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return unknown
    limits = _parse(text, card_count)
    if limits is None:
        return unknown
    return tuple(limits.get(index) for index in range(card_count))


def _parse(text: str, card_count: int) -> dict[int, float] | None:
    lines = text.splitlines()
    if any(line.endswith("\\") for line in lines):
        return None
    limits: dict[int, float] = {}
    section = ""
    service_type = "simple"  # systemd's default when there is no Type=
    exec_starts = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped
            continue
        if stripped.startswith(("#", ";")):
            continue
        if section == "[Service]" and "=" in stripped:
            key, value = (part.strip() for part in stripped.split("=", 1))
            if key == "Type":
                service_type = value
            elif key == "ExecStart":
                # An empty ExecStart= clears the earlier ones, as in systemd.
                exec_starts = exec_starts + 1 if value else 0
        if "nvidia-smi" not in stripped:
            continue
        if "-pl" not in stripped and "power-limit" not in stripped:
            continue
        match = _POWER_LIMIT_LINE.match(stripped)
        if section != "[Service]" or match is None:
            return None
        watts = float(match.group("watts"))
        if match.group("card") is None:
            limits = dict.fromkeys(range(card_count), watts)
        else:
            limits[int(match.group("card"))] = watts
    if exec_starts > 1 and service_type != "oneshot":
        return None  # systemd refuses to load the unit, so nothing is applied at boot
    return limits
