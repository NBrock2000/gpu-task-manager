"""The root-only Power limit helper (helper/set_power_limit.py), with a fake nvidia-smi.

The helper is a standalone script (installed outside the clone), so it is loaded
from its file rather than imported from the package.
"""

import contextlib
import importlib.util
import os
import stat
import threading
from pathlib import Path

import pytest

HELPER = Path(__file__).resolve().parent.parent / "helper" / "set_power_limit.py"
# Real files and command output from llm-server.
LLM_SERVER = Path(__file__).resolve().parent / "fixtures" / "llm-server"


def load_helper():
    spec = importlib.util.spec_from_file_location("set_power_limit", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


helper = load_helper()


@pytest.fixture(autouse=True)
def no_real_boot_file(tmp_path, monkeypatch):
    """Tests that don't pass their own unit file get a throwaway one, never /etc."""
    default = tmp_path / "default" / "gpu-power-limit.service"
    default.parent.mkdir()
    default.write_text(ORIGINAL_UNIT, newline="\n")
    monkeypatch.setattr(helper, "UNIT_PATH", default)
    monkeypatch.setattr(helper, "run_systemctl", lambda args: (0, "", ""))


class FakeNvidiaSmi:
    """Answers the helper's one query and records any change it makes."""

    def __init__(self, ranges=((150.0, 300.0), (150.0, 300.0)), set_fails=False):
        self.ranges = ranges
        self.set_fails = set_fails
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        if args[0].startswith("--query-gpu"):
            lines = [f"{i}, {low:.2f}, {high:.2f}" for i, (low, high) in enumerate(self.ranges)]
            return 0, "\n".join(lines) + "\n", ""
        if self.set_fails:
            return 4, "", "Insufficient Permissions"
        return 0, "Power limit for GPU 00000000:00:09.0 was set to 250.00 W from 180.00 W.\n", ""

    @property
    def changes(self):
        return [call for call in self.calls if "-pl" in call]


def run(argv, smi=None, capsys=None):
    smi = smi or FakeNvidiaSmi()
    code = helper.main(argv, nvidia_smi=smi)
    return code, smi


def test_sets_a_cards_power_limit_in_whole_watts(capsys):
    code, smi = run(["1", "250"])

    assert code == 0
    assert smi.changes == [["-i", "1", "-pl", "250"]]


@pytest.mark.parametrize("watts", ["150", "300"])
def test_the_ends_of_the_cards_own_range_are_allowed(watts):
    code, smi = run(["0", watts])

    assert code == 0
    assert smi.changes == [["-i", "0", "-pl", watts]]


@pytest.mark.parametrize("watts", ["149", "301", "1000"])
def test_refuses_watts_outside_the_cards_own_range(watts, capsys):
    code, smi = run(["0", watts])

    assert code == helper.REFUSED
    assert smi.changes == []
    assert "150" in capsys.readouterr().err


def test_range_comes_from_that_card(capsys):
    smi = FakeNvidiaSmi(ranges=((150.0, 300.0), (100.0, 250.0)))

    assert helper.main(["1", "120"], nvidia_smi=smi) == 0
    assert helper.main(["1", "260"], nvidia_smi=smi) == helper.REFUSED
    assert smi.changes == [["-i", "1", "-pl", "120"]]


def test_refuses_a_card_that_does_not_exist(capsys):
    code, smi = run(["2", "200"])

    assert code == helper.REFUSED
    assert smi.changes == []
    assert "Card 2" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["0"],
        ["0", "200", "extra"],
        ["0", "200.5"],
        ["0", "-200"],
        ["-1", "200"],
        ["+0", "200"],
        ["0", "+200"],
        ["0", " 200"],
        ["0", "2e2"],
        ["0", "200W"],
        ["-i", "0"],
        ["0", "-pm"],
        ["0", "200; reboot"],
        ["0", "٢٠٠"],  # Arabic-Indic digits: Python's int() accepts them; the helper must not
        ["0", "0" * 40 + "200"],
    ],
)
def test_refuses_anything_but_a_card_index_and_whole_watts(argv, capsys):
    code, smi = run(argv)

    assert code == helper.REFUSED
    assert smi.calls == []
    assert "usage" in capsys.readouterr().err.lower()


def test_refuses_when_nvidia_smi_reports_no_range(capsys):
    class NoRange(FakeNvidiaSmi):
        def __call__(self, args):
            self.calls.append(list(args))
            return 0, "0, [N/A], [N/A]\n", ""

    smi = NoRange()
    assert helper.main(["0", "200"], nvidia_smi=smi) == helper.FAILED
    assert smi.changes == []


def test_reports_a_failed_change(capsys):
    code, smi = run(["0", "200"], smi=FakeNvidiaSmi(set_fails=True))

    assert code == helper.FAILED
    assert "Insufficient Permissions" in capsys.readouterr().err


def test_runs_nvidia_smi_by_absolute_path_with_a_fixed_environment(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen["command"] = command
        seen["env"] = kwargs.get("env")

        class Done:
            returncode = 0
            stdout = "ok"
            stderr = ""

        return Done()

    monkeypatch.setattr(helper.subprocess, "run", fake_run)
    helper.run_nvidia_smi(["-i", "0", "-pl", "200"])

    assert seen["command"] == [helper.NVIDIA_SMI, "-i", "0", "-pl", "200"]
    assert Path(helper.NVIDIA_SMI).is_absolute() or helper.NVIDIA_SMI.startswith("/")
    assert seen["env"] == {"PATH": "/usr/bin:/bin"}


# --- Boot power limit: the helper also edits gpu-power-limit.service -------------

# The file as it was on llm-server before the helper first edited it (its .bak there).
ORIGINAL_UNIT = (LLM_SERVER / "gpu-power-limit.service.bak").read_bytes().decode()
# The same file on llm-server after the helper edited it.
EDITED_UNIT = (LLM_SERVER / "gpu-power-limit.service").read_bytes().decode()


def unit_with(*power_lines, original=ORIGINAL_UNIT):
    return original.replace("ExecStart=/usr/bin/nvidia-smi -pl 180\n", "".join(f"{line}\n" for line in power_lines))


class FakeSystemctl:
    def __init__(self, code=0):
        self.code = code
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        return self.code, "", "" if self.code == 0 else "Failed to reload"


@pytest.fixture
def unit(tmp_path):
    path = tmp_path / "etc" / "gpu-power-limit.service"
    path.parent.mkdir()
    path.write_text(ORIGINAL_UNIT, newline="\n")
    return path


def read_unit(path):
    return path.read_bytes().decode()


def set_with_unit(argv, unit_path, smi=None, systemctl=None):
    smi = smi or FakeNvidiaSmi()
    systemctl = systemctl or FakeSystemctl()
    code = helper.main(argv, nvidia_smi=smi, unit_path=unit_path, systemctl=systemctl)
    return code, smi, systemctl


def test_the_fake_range_answer_matches_llm_servers_real_one():
    real = (LLM_SERVER / "nvidia-smi-power-limit-range.csv").read_bytes().decode()

    assert FakeNvidiaSmi()(["--query-gpu=index,power.min_limit,power.max_limit"])[1] == real


def test_the_edit_gives_the_same_file_the_helper_left_on_llm_server(unit, capsys):
    assert set_with_unit(["0", "180"], unit)[0] == helper.OK

    assert read_unit(unit) == EDITED_UNIT
    assert read_unit(helper.backup_path(unit)) == ORIGINAL_UNIT


def test_a_change_replaces_the_single_power_limit_line_with_one_line_per_card(unit, capsys):
    code, smi, _ = set_with_unit(["1", "250"], unit)

    assert code == helper.OK
    assert smi.changes == [["-i", "1", "-pl", "250"]]
    assert read_unit(unit) == unit_with(
        "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 180",
        "ExecStart=/usr/bin/nvidia-smi -i 1 -pl 250",
    )


def test_the_original_file_is_backed_up_before_the_first_edit_and_never_overwritten(unit, capsys):
    backup = unit.with_name("gpu-power-limit.service.bak")

    set_with_unit(["1", "250"], unit)
    assert read_unit(backup) == ORIGINAL_UNIT

    set_with_unit(["0", "200"], unit)
    assert read_unit(backup) == ORIGINAL_UNIT
    assert helper.backup_path(unit) == backup


def test_a_later_change_updates_only_that_cards_line(unit, capsys):
    set_with_unit(["1", "250"], unit)
    set_with_unit(["0", "160"], unit)

    assert read_unit(unit) == unit_with(
        "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 160",
        "ExecStart=/usr/bin/nvidia-smi -i 1 -pl 250",
    )


def test_a_hand_edited_file_with_per_card_lines_keeps_the_other_cards_value(unit, capsys):
    unit.write_text(unit_with("ExecStart=nvidia-smi -i 0 -pl 210.5", "ExecStart=nvidia-smi -i 1 -pl 275"), newline="\n")

    assert set_with_unit(["0", "190"], unit)[0] == helper.OK
    assert read_unit(unit) == unit_with("ExecStart=nvidia-smi -i 0 -pl 190", "ExecStart=nvidia-smi -i 1 -pl 275")


def test_the_unit_reloads_after_an_edit_without_restarting_anything(unit, capsys):
    _, _, systemctl = set_with_unit(["1", "250"], unit)

    assert systemctl.calls == [["daemon-reload"]]


def test_setting_the_boot_power_limit_it_already_has_leaves_the_file_alone(unit, capsys):
    _, _, systemctl = set_with_unit(["0", "180"], unit)

    assert read_unit(unit) == unit_with(
        "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 180", "ExecStart=/usr/bin/nvidia-smi -i 1 -pl 180"
    )
    systemctl.calls.clear()
    set_with_unit(["0", "180"], unit, systemctl=systemctl)
    assert systemctl.calls == []


def test_a_failed_reload_still_counts_as_saved(unit, capsys):
    code, _, _ = set_with_unit(["1", "250"], unit, systemctl=FakeSystemctl(code=1))

    assert code == helper.OK
    assert "-i 1 -pl 250" in read_unit(unit)
    assert "daemon-reload" in capsys.readouterr().err


def test_a_missing_boot_file_still_applies_the_live_change_and_says_why_boot_was_not_saved(tmp_path, capsys):
    missing = tmp_path / "gpu-power-limit.service"

    code, smi, systemctl = set_with_unit(["1", "250"], missing)

    assert code == helper.BOOT_NOT_SAVED
    assert smi.changes == [["-i", "1", "-pl", "250"]]
    assert not missing.exists()
    assert systemctl.calls == []
    err = capsys.readouterr().err
    assert "Boot power limit was not saved" in err
    assert "does not exist" in err


@pytest.mark.parametrize(
    "power_line",
    [
        "ExecStart=/bin/sh -c '/usr/bin/nvidia-smi -pl 180'",
        'ExecStart=/bin/sh -c "nvidia-smi -pm 1 && nvidia-smi -pl 180"',
        "ExecStart=/usr/bin/nvidia-smi --power-limit=180",
        "ExecStart=/usr/bin/nvidia-smi -pl 180 -i 0",
        "ExecStart=/usr/bin/nvidia-smi -i 00000000:00:07.0 -pl 180",
        "ExecStartPost=/usr/bin/nvidia-smi -pl 180",
        "ExecStart=/usr/bin/nvidia-smi \\\n  -pl 180",
    ],
)
def test_an_unknown_shape_is_left_untouched_and_reported(unit, power_line, capsys):
    original = unit_with(power_line)
    unit.write_text(original, newline="\n")

    code, smi, _ = set_with_unit(["1", "250"], unit)

    assert code == helper.BOOT_NOT_SAVED
    assert smi.changes == [["-i", "1", "-pl", "250"]]
    assert read_unit(unit) == original
    assert not helper.backup_path(unit).exists()
    assert "not saved" in capsys.readouterr().err


def test_a_file_with_no_power_limit_line_is_reported(unit, capsys):
    unit.write_text(unit_with(), newline="\n")

    assert set_with_unit(["1", "250"], unit)[0] == helper.BOOT_NOT_SAVED
    assert "no nvidia-smi Power limit line" in capsys.readouterr().err


def test_commented_out_power_limit_lines_are_ignored(unit, capsys):
    unit.write_text(
        unit_with("#ExecStart=/bin/sh -c 'nvidia-smi -pl 200'", "ExecStart=/usr/bin/nvidia-smi -pl 180"), newline="\n"
    )

    assert set_with_unit(["1", "250"], unit)[0] == helper.OK
    assert read_unit(unit) == unit_with(
        "#ExecStart=/bin/sh -c 'nvidia-smi -pl 200'",
        "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 180",
        "ExecStart=/usr/bin/nvidia-smi -i 1 -pl 250",
    )


def test_windows_line_endings_are_kept(unit, capsys):
    unit.write_bytes(ORIGINAL_UNIT.replace("\n", "\r\n").encode())

    set_with_unit(["1", "250"], unit)

    expected = unit_with("ExecStart=/usr/bin/nvidia-smi -i 0 -pl 180", "ExecStart=/usr/bin/nvidia-smi -i 1 -pl 250")
    assert read_unit(unit) == expected.replace("\n", "\r\n")


@pytest.mark.skipif(not hasattr(os, "chown"), reason="file modes are POSIX-only")
def test_the_edited_file_keeps_its_mode(unit, capsys):
    os.chmod(unit, 0o644)

    set_with_unit(["1", "250"], unit)

    assert stat.S_IMODE(unit.stat().st_mode) == 0o644
    assert stat.S_IMODE(helper.backup_path(unit).stat().st_mode) == 0o644


def test_the_boot_file_is_not_touched_when_the_live_change_fails_or_is_refused(unit, capsys):
    assert set_with_unit(["1", "250"], unit, smi=FakeNvidiaSmi(set_fails=True))[0] == helper.FAILED
    assert set_with_unit(["1", "999"], unit)[0] == helper.REFUSED

    assert read_unit(unit) == ORIGINAL_UNIT
    assert not helper.backup_path(unit).exists()


def test_no_temporary_files_are_left_behind(unit, capsys):
    set_with_unit(["1", "250"], unit)

    assert sorted(p.name for p in unit.parent.iterdir()) == ["gpu-power-limit.service", "gpu-power-limit.service.bak"]


def test_the_boot_file_path_cannot_come_from_the_command_line(unit, capsys):
    code, smi, _ = set_with_unit(["1", "250", str(unit)], unit)

    assert code == helper.REFUSED
    assert read_unit(unit) == ORIGINAL_UNIT
    assert load_helper().UNIT_PATH == Path("/etc/systemd/system/gpu-power-limit.service")


# llm-server's file hand-edited to drop Type=oneshot (so systemd treats it as Type=simple),
# with -pm 1 as ExecStartPre=. systemd refuses to load a non-oneshot unit with two ExecStart=.
SIMPLE_UNIT = (
    ORIGINAL_UNIT.replace("Type=oneshot\n", "")
    .replace("RemainAfterExit=yes\n", "")
    .replace("ExecStart=/usr/bin/nvidia-smi -pm 1", "ExecStartPre=/usr/bin/nvidia-smi -pm 1")
)


@pytest.mark.parametrize("service_type", ["", "Type=simple\n", "Type=exec\n"])
def test_a_unit_that_is_not_oneshot_is_never_given_two_execstart_lines(unit, service_type, capsys):
    original = SIMPLE_UNIT.replace("[Service]\n", f"[Service]\n{service_type}")
    unit.write_text(original, newline="\n")

    code, smi, systemctl = set_with_unit(["1", "250"], unit)

    assert code == helper.BOOT_NOT_SAVED
    assert smi.changes == [["-i", "1", "-pl", "250"]]
    assert read_unit(unit) == original
    assert not helper.backup_path(unit).exists()
    assert systemctl.calls == []
    err = capsys.readouterr().err
    assert "Boot power limit was not saved" in err
    assert "Type=oneshot" in err


def test_a_oneshot_unit_with_execstartpre_gets_one_line_per_card(unit, capsys):
    unit.write_text(SIMPLE_UNIT.replace("[Service]\n", "[Service]\nType=oneshot\n"), newline="\n")

    assert set_with_unit(["1", "250"], unit)[0] == helper.OK
    assert "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 180\nExecStart=/usr/bin/nvidia-smi -i 1 -pl 250\n" in read_unit(unit)


def test_two_cards_changed_at_nearly_the_same_moment_both_keep_their_boot_power_limit(unit, monkeypatch, capsys):
    # Card 0 to 250 W and Card 1 to 200 W from two tabs: Card 1's helper starts while
    # Card 0's is about to write. Both must not read the original "-pl 180".
    # The real helper locks with flock (Linux only); a thread lock stands in here.
    shared = threading.Lock()

    @contextlib.contextmanager
    def boot_file_lock(unit_path):
        with shared:
            yield

    def change(card, watts):
        helper.main(
            [card, watts],
            nvidia_smi=FakeNvidiaSmi(),
            unit_path=unit,
            systemctl=FakeSystemctl(),
            boot_file_lock=boot_file_lock,
        )

    card_1 = threading.Thread(target=change, args=("1", "200"))
    real_replace = helper._replace_atomically

    def replace_while_card_1_starts(unit_path, content, stat):
        if not card_1.is_alive() and card_1.ident is None:
            card_1.start()
            card_1.join(timeout=0.5)  # with no lock, Card 1's whole change runs here
        real_replace(unit_path, content, stat)

    monkeypatch.setattr(helper, "_replace_atomically", replace_while_card_1_starts)

    change("0", "250")
    card_1.join(timeout=5)

    assert read_unit(unit) == unit_with(
        "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 250",
        "ExecStart=/usr/bin/nvidia-smi -i 1 -pl 200",
    )


def test_a_single_card_unit_that_is_not_oneshot_can_still_be_saved(unit, capsys):
    unit.write_text(SIMPLE_UNIT, newline="\n")

    code, _, _ = set_with_unit(["0", "250"], unit, smi=FakeNvidiaSmi(ranges=((150.0, 300.0),)))

    assert code == helper.OK
    assert read_unit(unit) == SIMPLE_UNIT.replace("-pl 180", "-i 0 -pl 250")
