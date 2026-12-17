"""The root-only Power limit helper (helper/set_power_limit.py), with a fake nvidia-smi.

The helper is a standalone script (installed outside the clone), so it is loaded
from its file rather than imported from the package.
"""

import importlib.util
from pathlib import Path

import pytest

HELPER = Path(__file__).resolve().parent.parent / "helper" / "set_power_limit.py"


def load_helper():
    spec = importlib.util.spec_from_file_location("set_power_limit", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


helper = load_helper()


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
        return 0, "Power limit for GPU 00000000:00:07.0 was set to 250.00 W from 180.00 W.\n", ""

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
