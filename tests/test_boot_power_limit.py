"""Reading each Card's Boot power limit from gpu-power-limit.service (read-only).

The helper has its own copy of this parsing (it may import nothing from the app);
these tests use the same unit file shapes as tests/test_power_helper.py, built from
llm-server's real file.
"""

from pathlib import Path

import pytest

from gpu_task_manager.boot_power_limit import read_boot_power_limits

LLM_SERVER = Path(__file__).resolve().parent / "fixtures" / "llm-server"
# llm-server's file before the helper first edited it, with its power line as a slot.
ORIGINAL = (LLM_SERVER / "gpu-power-limit.service.bak").read_bytes().decode()
UNIT = ORIGINAL.replace("ExecStart=/usr/bin/nvidia-smi -pl 180", "{power_lines}")


def test_llm_servers_real_files_give_both_cards_180_w():
    assert read_boot_power_limits(LLM_SERVER / "gpu-power-limit.service.bak", card_count=2) == (180.0, 180.0)
    assert read_boot_power_limits(LLM_SERVER / "gpu-power-limit.service", card_count=2) == (180.0, 180.0)


def unit_file(tmp_path, *power_lines):
    path = tmp_path / "gpu-power-limit.service"
    path.write_text(UNIT.format(power_lines="\n".join(power_lines)), newline="\n")
    return path


def test_the_single_line_from_install_day_gives_every_card_the_same_boot_power_limit(tmp_path):
    path = unit_file(tmp_path, "ExecStart=/usr/bin/nvidia-smi -pl 180")

    assert read_boot_power_limits(path, card_count=2) == (180.0, 180.0)


def test_per_card_lines_give_each_card_its_own(tmp_path):
    path = unit_file(
        tmp_path, "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 160", "ExecStart=/usr/bin/nvidia-smi -i 1 -pl 250"
    )

    assert read_boot_power_limits(path, card_count=2) == (160.0, 250.0)


def test_a_later_line_wins_like_it_does_at_boot(tmp_path):
    path = unit_file(
        tmp_path,
        "ExecStart=nvidia-smi -i 1 -pl 250",
        "ExecStart=nvidia-smi -pl 200",
        "ExecStart=nvidia-smi -i 0 -pl 210.5",
    )

    assert read_boot_power_limits(path, card_count=2) == (210.5, 200.0)


def test_a_card_with_no_line_has_no_known_boot_power_limit(tmp_path):
    path = unit_file(tmp_path, "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 160")

    assert read_boot_power_limits(path, card_count=2) == (160.0, None)


def test_a_missing_file_means_no_card_has_a_known_boot_power_limit(tmp_path):
    assert read_boot_power_limits(tmp_path / "nope.service", card_count=2) == (None, None)


@pytest.mark.parametrize(
    "power_line",
    [
        "ExecStart=/bin/sh -c '/usr/bin/nvidia-smi -pl 180'",
        "ExecStart=/usr/bin/nvidia-smi --power-limit=180",
        "ExecStart=/usr/bin/nvidia-smi -pl 180 -i 0",
        "ExecStartPost=/usr/bin/nvidia-smi -pl 180",
    ],
)
def test_an_unknown_shape_means_unknown_rather_than_a_guess(tmp_path, power_line):
    path = unit_file(tmp_path, "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 160", power_line)

    assert read_boot_power_limits(path, card_count=2) == (None, None)


def test_commented_out_lines_do_not_count(tmp_path):
    path = unit_file(tmp_path, "ExecStart=/usr/bin/nvidia-smi -pl 180", "# ExecStart=/usr/bin/nvidia-smi -pl 300")

    assert read_boot_power_limits(path, card_count=2) == (180.0, 180.0)


# llm-server's file hand-edited to drop Type=oneshot. No Type= means Type=simple,
# which allows only one ExecStart=.
SIMPLE_UNIT = (
    UNIT.replace("Type=oneshot\n", "")
    .replace("RemainAfterExit=yes\n", "")
    .replace("ExecStart=/usr/bin/nvidia-smi -pm 1", "ExecStartPre=/usr/bin/nvidia-smi -pm 1")
)


def simple_unit_file(tmp_path, *power_lines):
    path = tmp_path / "gpu-power-limit.service"
    path.write_text(SIMPLE_UNIT.format(power_lines="\n".join(power_lines)), newline="\n")
    return path


def test_a_unit_that_is_not_oneshot_with_one_power_limit_line_still_boots_with_it(tmp_path):
    path = simple_unit_file(tmp_path, "ExecStart=/usr/bin/nvidia-smi -pl 180")

    assert read_boot_power_limits(path, card_count=2) == (180.0, 180.0)


def test_a_unit_that_is_not_oneshot_with_two_execstart_lines_boots_with_no_known_limit(tmp_path):
    # systemd refuses to load such a unit, so no Power limit is applied at boot.
    path = simple_unit_file(
        tmp_path, "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 160", "ExecStart=/usr/bin/nvidia-smi -i 1 -pl 250"
    )

    assert read_boot_power_limits(path, card_count=2) == (None, None)
