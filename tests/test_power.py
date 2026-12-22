import subprocess
from pathlib import Path

import pytest

from gpu_task_manager.power import (
    HELPER_PATH,
    UNLOCK_SECONDS,
    PowerLimitError,
    PowerUnlocks,
    SudoHelperPowerLimitSetter,
)

POWER_SETTER_TS = Path(__file__).resolve().parent.parent / "web" / "src" / "powerSetter.ts"


def test_the_page_says_how_long_an_unlock_really_lasts():
    assert f"export const UNLOCK_MINUTES = {UNLOCK_SECONDS // 60};" in POWER_SETTER_TS.read_text(encoding="utf-8")


class FakeRun:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.result = subprocess.CompletedProcess([], returncode, stdout, stderr)
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        assert kwargs.get("timeout")
        return self.result


def test_real_setter_runs_only_the_helper_through_sudo_without_prompting():
    run = FakeRun()

    SudoHelperPowerLimitSetter(run=run).set_power_limit(1, 250)

    assert run.commands == [["sudo", "-n", HELPER_PATH, "1", "250"]]
    assert HELPER_PATH == "/usr/local/libexec/gpu-task-manager/set-power-limit"


def test_real_setter_passes_on_the_helpers_reason_for_refusing():
    run = FakeRun(returncode=2, stderr="Card 0's Power limit must be between 150 and 300 W, not 400 W.\n")

    with pytest.raises(PowerLimitError, match="between 150 and 300 W"):
        SudoHelperPowerLimitSetter(run=run).set_power_limit(0, 400)


def test_real_setter_reports_nothing_more_when_the_boot_power_limit_was_saved():
    assert SudoHelperPowerLimitSetter(run=FakeRun()).set_power_limit(1, 250) is None


def test_real_setter_passes_on_why_the_boot_power_limit_was_not_saved_without_failing():
    reason = (
        "Card 1 is now at 250 W, but its Boot power limit was not saved because "
        "/etc/systemd/system/gpu-power-limit.service does not exist. "
        "It will go back to its old limit after a reboot.\n"
    )
    run = FakeRun(returncode=3, stdout="Power limit for GPU ... was set to 250.00 W\n", stderr=reason)

    assert SudoHelperPowerLimitSetter(run=run).set_power_limit(1, 250) == reason.strip()


def test_real_setter_explains_a_missing_sudo_rule():
    run = FakeRun(returncode=1, stderr="sudo: a password is required\n")

    with pytest.raises(PowerLimitError, match="install.sh"):
        SudoHelperPowerLimitSetter(run=run).set_power_limit(0, 200)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_an_unlock_lasts_15_minutes():
    clock = Clock()
    unlocks = PowerUnlocks(clock=clock)
    token = unlocks.unlock()

    clock.now += 15 * 60 - 1
    assert unlocks.is_unlocked(token)
    assert unlocks.seconds_left(token) == 1
    clock.now += 1
    assert not unlocks.is_unlocked(token)
    assert unlocks.seconds_left(token) == 0


def test_unknown_or_missing_tokens_are_not_unlocked():
    unlocks = PowerUnlocks(clock=Clock())
    token = unlocks.unlock()

    assert not unlocks.is_unlocked(None)
    assert not unlocks.is_unlocked("")
    assert not unlocks.is_unlocked(token + "x")


def test_tokens_are_random_and_long():
    unlocks = PowerUnlocks(clock=Clock())
    tokens = {unlocks.unlock() for _ in range(20)}

    assert len(tokens) == 20
    assert all(len(token) >= 32 for token in tokens)
