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

After the live change it makes the same value that Card's Boot power limit by
editing /etc/systemd/system/gpu-power-limit.service: the single
``nvidia-smi -pl W`` line becomes one ``nvidia-smi -i N -pl W`` line per Card
(other Cards keep their current Boot power limit) and every other line is left
exactly as it was. Before its first edit it saves the original file next to it as
gpu-power-limit.service.bak (an existing backup is never replaced). It only
understands plain ``ExecStart=/usr/bin/nvidia-smi ...`` lines; any other shape is
left untouched and reported. It never writes a unit systemd would refuse to load:
several ``ExecStart=`` lines need ``Type=oneshot``, so a unit without it (no
``Type=`` means simple) is also left untouched and reported.

Exit codes: 0 done, 2 refused (nothing changed), 1 nvidia-smi failed,
3 live Power limit set but the Boot power limit was not saved (reason on stderr).
"""

from __future__ import annotations

import contextlib
import os
import re
import stat as statmodule
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from pathlib import Path

try:
    import fcntl
except ImportError:  # not Linux: only the tests run there, and they pass their own lock
    fcntl = None  # type: ignore[assignment]

NVIDIA_SMI = "/usr/bin/nvidia-smi"
SYSTEMCTL = "/usr/bin/systemctl"
# Fixed on purpose: the file to edit never comes from the command line.
UNIT_PATH = Path("/etc/systemd/system/gpu-power-limit.service")
OK = 0
FAILED = 1
REFUSED = 2
BOOT_NOT_SAVED = 3
USAGE = "usage: set-power-limit CARD WATTS  (a Card index and a whole number of watts, e.g. 1 250)"

# ASCII digits only, no sign, no leading zeros, short. str.isdigit() and int() would
# also accept other scripts' digits, spaces and underscores.
_CARD_INDEX = re.compile(r"(0|[1-9][0-9]{0,2})\Z", re.ASCII)
_WATTS = re.compile(r"[1-9][0-9]{0,4}\Z", re.ASCII)

# A Power limit line the helper understands: ExecStart= a plain nvidia-smi
# (optionally by absolute path, optionally with systemd's "-" ignore-failure
# prefix), then either "-pl W" for every Card or "-i N -pl W" for one Card.
_POWER_LIMIT_LINE = re.compile(
    r"ExecStart=(?P<command>-?(?:/[A-Za-z0-9_./-]*/)?nvidia-smi)"
    r" +(?:-i +(?P<card>0|[1-9][0-9]{0,2}) +)?-pl +(?P<watts>[1-9][0-9]{0,4}(?:\.[0-9]+)?) *\Z",
    re.ASCII,
)

# nvidia-smi arguments in, (exit code, stdout, stderr) out. Tests pass a fake.
NvidiaSmi = Callable[[Sequence[str]], "tuple[int, str, str]"]
# Same for systemctl.
Systemctl = Callable[[Sequence[str]], "tuple[int, str, str]"]
# Held around reading, editing and replacing the unit file. Tests pass a fake.
BootFileLock = Callable[[Path], AbstractContextManager[None]]


class Refused(Exception):
    """The request is not "set Card N to X watts" within that Card's range."""


class Failed(Exception):
    """nvidia-smi could not answer or could not make the change."""


class BootFileProblem(Exception):
    """The boot file is missing or not in a shape the helper can safely edit.

    The message completes "... was not saved because ...".
    """


def _run(program: str, args: Sequence[str]) -> tuple[int, str, str]:
    done = subprocess.run([program, *args], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}, check=False)
    return done.returncode, done.stdout, done.stderr


def run_nvidia_smi(args: Sequence[str]) -> tuple[int, str, str]:
    return _run(NVIDIA_SMI, args)


def run_systemctl(args: Sequence[str]) -> tuple[int, str, str]:
    return _run(SYSTEMCTL, args)


def parse_request(argv: Sequence[str]) -> tuple[int, int]:
    """``["1", "250"]`` -> ``(1, 250)``; anything else is refused."""
    if len(argv) != 2 or not _CARD_INDEX.match(argv[0]) or not _WATTS.match(argv[1]):
        raise Refused(USAGE)
    return int(argv[0]), int(argv[1])


def read_power_limit_ranges(nvidia_smi: NvidiaSmi) -> dict[int, tuple[float, float]]:
    """Each Card's supported Power limit range in watts, by Card index."""
    code, out, err = nvidia_smi(["--query-gpu=index,power.min_limit,power.max_limit", "--format=csv,noheader,nounits"])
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


def read_boot_power_limits(text: str, card_count: int) -> dict[int, float]:
    """Each Card's Boot power limit as the unit file sets it, by Card index.

    Lines run in order, so a later line wins; an all-Cards line (``-pl W``) sets
    every Card. Raises ``BootFileProblem`` if the file is not in a known shape.
    """
    limits, _ = _scan_unit(text, card_count)
    return limits


def _scan_unit(text: str, card_count: int) -> tuple[dict[int, float], list[int]]:
    """(Boot power limits by Card, line numbers of the Power limit lines) in ``text``."""
    lines = text.splitlines(keepends=True)
    if any(line.rstrip("\r\n").endswith("\\") for line in lines):
        raise BootFileProblem("it continues a line with a backslash")
    limits: dict[int, float] = {}
    positions: list[int] = []
    section = ""
    for number, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped
            continue
        if not _mentions_power_limit(stripped):
            continue
        if section != "[Service]":
            raise BootFileProblem(f"it sets a Power limit outside [Service]: {stripped}")
        match = _POWER_LIMIT_LINE.match(stripped)
        if match is None:
            raise BootFileProblem(f"this line is not a plain ExecStart=nvidia-smi line: {stripped}")
        positions.append(number)
        watts = float(match.group("watts"))
        if match.group("card") is None:
            limits = dict.fromkeys(range(card_count), watts)
        else:
            limits[int(match.group("card"))] = watts
    if not positions:
        raise BootFileProblem("it has no nvidia-smi Power limit line")
    return limits, positions


def _mentions_power_limit(line: str) -> bool:
    if line.startswith(("#", ";")):
        return False
    return "nvidia-smi" in line and ("-pl" in line or "power-limit" in line)


def rewrite_boot_power_limit(text: str, card: int, watts: int, card_count: int) -> str:
    """``text`` with one ``nvidia-smi -i N -pl W`` line per Card and Card ``card`` at ``watts``.

    Every other line stays exactly as it was. Cards with no known Boot power limit
    get no line, except ``card``.
    """
    limits, positions = _scan_unit(text, card_count)
    limits[card] = float(watts)
    lines = text.splitlines(keepends=True)
    first = lines[positions[0]]
    match = _POWER_LIMIT_LINE.match(first.strip())
    assert match is not None  # _scan_unit only returns lines that match
    command = match.group("command")
    ending = first[len(first.rstrip("\r\n")) :]
    block = (ending or "\n").join(
        f"ExecStart={command} -i {index} -pl {limits[index]:g}" for index in sorted(limits)
    ) + ending
    out = []
    for number, line in enumerate(lines):
        if number == positions[0]:
            out.append(block)
        elif number not in positions:
            out.append(line)
    new_text = "".join(out)
    if not systemd_would_load(new_text):
        raise BootFileProblem(
            "gpu-power-limit.service is not Type=oneshot, so systemd would refuse the one "
            "ExecStart= line per Card it needs (add Type=oneshot under [Service] by hand first)"
        )
    return new_text


def systemd_would_load(text: str) -> bool:
    """False if ``text`` has several ExecStart= lines without Type=oneshot, which systemd rejects.

    No Type= means Type=simple. An empty ``ExecStart=`` clears the earlier ones, as in systemd.
    """
    service_type = "simple"
    exec_starts = 0
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped
            continue
        if section != "[Service]" or stripped.startswith(("#", ";")) or "=" not in stripped:
            continue
        key, value = (part.strip() for part in stripped.split("=", 1))
        if key == "Type":
            service_type = value
        elif key == "ExecStart":
            exec_starts = exec_starts + 1 if value else 0
    return exec_starts <= 1 or service_type == "oneshot"


def save_boot_power_limit(card: int, watts: int, card_count: int, unit_path: Path) -> bool:
    """Make ``watts`` Card ``card``'s Boot power limit in ``unit_path``; True if the file changed.

    Backs the file up (once; an existing backup is never replaced) and swaps the
    new text in atomically with the old file's mode and owner.
    """
    if unit_path.is_symlink():
        raise BootFileProblem(f"{unit_path} is a symbolic link")
    try:
        original = unit_path.read_bytes()
    except FileNotFoundError:
        raise BootFileProblem(f"{unit_path} does not exist") from None
    except OSError as error:
        raise BootFileProblem(f"{unit_path} could not be read ({error.strerror})") from None
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError:
        raise BootFileProblem(f"{unit_path} is not UTF-8 text") from None
    new_text = rewrite_boot_power_limit(text, card, watts, card_count)
    if new_text == text:
        return False
    stat = unit_path.stat()
    try:
        _write_backup(unit_path, original, stat)
        _replace_atomically(unit_path, new_text.encode("utf-8"), stat)
    except OSError as error:
        raise BootFileProblem(f"{unit_path} could not be written ({error.strerror or error})") from None
    return True


@contextlib.contextmanager
def lock_unit_folder(unit_path: Path) -> Iterator[None]:
    """Hold an exclusive flock on the unit file's folder, so two helpers edit one at a time.

    The folder rather than the file, because the file is swapped for a new one on
    every edit, and so no lock file is left lying around /etc/systemd/system.
    """
    if fcntl is None:
        yield
        return
    try:
        fd = os.open(unit_path.parent, os.O_RDONLY)
    except OSError as error:
        raise BootFileProblem(f"{unit_path.parent} could not be opened ({error.strerror})") from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def backup_path(unit_path: Path) -> Path:
    return unit_path.with_name(unit_path.name + ".bak")


def _write_backup(unit_path: Path, original: bytes, stat: os.stat_result) -> None:
    try:
        fd = os.open(backup_path(unit_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, "wb") as backup:
        backup.write(original)
        backup.flush()
        os.fsync(backup.fileno())
    _copy_mode_and_owner(backup_path(unit_path), stat)


def _replace_atomically(unit_path: Path, content: bytes, stat: os.stat_result) -> None:
    fd, temp_name = tempfile.mkstemp(prefix=f".{unit_path.name}.", dir=unit_path.parent)
    try:
        with os.fdopen(fd, "wb") as temp:
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        _copy_mode_and_owner(Path(temp_name), stat)
        os.replace(temp_name, unit_path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp_name)
        raise


def _copy_mode_and_owner(path: Path, stat: os.stat_result) -> None:
    os.chmod(path, statmodule.S_IMODE(stat.st_mode))
    if hasattr(os, "chown"):
        with contextlib.suppress(PermissionError):
            os.chown(path, stat.st_uid, stat.st_gid)


def main(
    argv: Sequence[str],
    nvidia_smi: NvidiaSmi | None = None,
    *,
    unit_path: Path | None = None,
    systemctl: Systemctl | None = None,
    boot_file_lock: BootFileLock | None = None,
) -> int:
    """Run the helper. Every argument after ``argv`` is for tests only."""
    nvidia_smi = nvidia_smi or run_nvidia_smi
    unit_path = unit_path or UNIT_PATH
    systemctl = systemctl or run_systemctl
    boot_file_lock = boot_file_lock or lock_unit_folder
    try:
        card, watts = parse_request(argv)
        ranges = read_power_limit_ranges(nvidia_smi)
        check_in_range(card, watts, ranges)
        print(set_live_power_limit(card, watts, nvidia_smi))
        # The live change has been made; a problem with the boot file must not undo it.
        # Locked, so a change to another Card at the same moment can't undo this one.
        with boot_file_lock(unit_path):
            saved = save_boot_power_limit(card, watts, len(ranges), unit_path)
        if saved:
            # Only so systemd stops warning that the file changed; daemon-reload
            # starts nothing, so no Power limit is reapplied now.
            code, out, err = systemctl(["daemon-reload"])
            if code != 0:
                print(
                    f"Saved the Boot power limit, but systemctl daemon-reload failed: {err.strip() or out.strip()}",
                    file=sys.stderr,
                )
    except BootFileProblem as problem:
        print(
            f"Card {card} is now at {watts} W, but its Boot power limit was not saved because "
            f"{problem}. It will go back to its old limit after a reboot.",
            file=sys.stderr,
        )
        return BOOT_NOT_SAVED
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return REFUSED
    except Failed as failure:
        print(failure, file=sys.stderr)
        return FAILED
    return OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
