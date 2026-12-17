#!/usr/bin/python3 -I
"""Set one Card's Power limit. The only thing GPU Task Manager may do as root.

    set-power-limit CARD WATTS      e.g. set-power-limit 1 250

install.sh copies this file to /usr/local/libexec/gpu-task-manager/set-power-limit
(owned by root, not writable by the service user) and lets only the service user
run it through sudo (see docs/adr/0001). It runs with the system Python and only
the standard library, so nothing the service user can change is ever loaded.

It accepts exactly a Card index and a whole number of watts, checks that the Card
exists and that the watts are inside that Card's own supported range (as NVIDIA
reports it), and then applies the change with nvidia-smi. Anything else is refused.

Exit codes: 0 done, 2 refused (nothing changed), 1 nvidia-smi failed.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable, Sequence

NVIDIA_SMI = "/usr/bin/nvidia-smi"
OK = 0
FAILED = 1
REFUSED = 2
USAGE = "usage: set-power-limit CARD WATTS  (a Card index and a whole number of watts, e.g. 1 250)"

# ASCII digits only, no sign, no leading zeros, short. str.isdigit() and int() would
# also accept other scripts' digits, spaces and underscores.
_CARD_INDEX = re.compile(r"(0|[1-9][0-9]{0,2})\Z", re.ASCII)
_WATTS = re.compile(r"[1-9][0-9]{0,4}\Z", re.ASCII)

# nvidia-smi arguments in, (exit code, stdout, stderr) out. Tests pass a fake.
NvidiaSmi = Callable[[Sequence[str]], "tuple[int, str, str]"]


class Refused(Exception):
    """The request is not "set Card N to X watts" within that Card's range."""


class Failed(Exception):
    """nvidia-smi could not answer or could not make the change."""


def run_nvidia_smi(args: Sequence[str]) -> tuple[int, str, str]:
    done = subprocess.run(
        [NVIDIA_SMI, *args], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}, check=False
    )
    return done.returncode, done.stdout, done.stderr


def parse_request(argv: Sequence[str]) -> tuple[int, int]:
    """``["1", "250"]`` -> ``(1, 250)``; anything else is refused."""
    if len(argv) != 2 or not _CARD_INDEX.match(argv[0]) or not _WATTS.match(argv[1]):
        raise Refused(USAGE)
    return int(argv[0]), int(argv[1])


def read_power_limit_ranges(nvidia_smi: NvidiaSmi) -> dict[int, tuple[float, float]]:
    """Each Card's supported Power limit range in watts, by Card index."""
    code, out, err = nvidia_smi(
        ["--query-gpu=index,power.min_limit,power.max_limit", "--format=csv,noheader,nounits"]
    )
    if code != 0:
        raise Failed(f"nvidia-smi could not list the Cards: {err.strip() or out.strip()}")
    ranges = {}
    for line in out.splitlines():
        if not line.strip():
            continue
        try:
            index, low, high = (field.strip() for field in line.split(","))
            ranges[int(index)] = (float(low), float(high))
        except ValueError:
            raise Failed(f"nvidia-smi did not report a Power limit range: {line.strip()}") from None
    return ranges


def check_in_range(card: int, watts: int, ranges: dict[int, tuple[float, float]]) -> None:
    if card not in ranges:
        raise Refused(f"There is no Card {card} on this Machine.")
    low, high = ranges[card]
    if not low <= watts <= high:
        raise Refused(f"Card {card}'s Power limit must be between {low:g} and {high:g} W, not {watts} W.")


def set_live_power_limit(card: int, watts: int, nvidia_smi: NvidiaSmi) -> str:
    code, out, err = nvidia_smi(["-i", str(card), "-pl", str(watts)])
    if code != 0:
        raise Failed(f"nvidia-smi could not set Card {card}'s Power limit: {err.strip() or out.strip()}")
    return out.strip()


def main(argv: Sequence[str], nvidia_smi: NvidiaSmi = run_nvidia_smi) -> int:
    try:
        card, watts = parse_request(argv)
        check_in_range(card, watts, read_power_limit_ranges(nvidia_smi))
        print(set_live_power_limit(card, watts, nvidia_smi))
        # Ticket #7 adds the Boot power limit here: after the live change succeeds,
        # rewrite this Card's line in /etc/systemd/system/gpu-power-limit.service
        # (backing the file up before the first edit). A problem with that file must
        # not undo the live change; report it on stderr with its own exit code.
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return REFUSED
    except Failed as failure:
        print(failure, file=sys.stderr)
        return FAILED
    return OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
