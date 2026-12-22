from pathlib import Path

from fake_nvml import (
    GIB,
    FakeCard,
    FakeNvml,
    FakeProcess,
    nvmlClocksEventReasonHwSlowdown,
    nvmlClocksEventReasonHwThermalSlowdown,
    nvmlClocksEventReasonSwPowerCap,
    nvmlClocksEventReasonSwThermalSlowdown,
)

from gpu_task_manager.nvml import NvmlReadingsSource, read_system_memory
from gpu_task_manager.readings import GpuProcessReading, ReadingsSource

FIXTURES = Path(__file__).parent / "fixtures"
PROC = FIXTURES / "proc"
MEMINFO = PROC / "meminfo"
PASSWD = FIXTURES / "passwd"
NOW = 1_800_000_000.0  # seconds, the fake clock
NOW_US = int(NOW * 1_000_000)


def make_source(
    *cards: FakeCard, boot_unit_path: Path = FIXTURES / "no-such.service"
) -> tuple[NvmlReadingsSource, FakeNvml]:
    fake = FakeNvml(list(cards))
    source = NvmlReadingsSource(
        nvml=fake.module(), proc_root=PROC, passwd_path=PASSWD, clock=lambda: NOW, boot_unit_path=boot_unit_path
    )
    return source, fake


def test_reports_every_card_nvml_sees_with_its_readings():
    source, _ = make_source(
        FakeCard(utilization_gpu=37, vram_used=5 * GIB),
        FakeCard(utilization_gpu=0, vram_used=1 * GIB),
    )

    readings = source.read()

    assert [
        (c.index, c.name, c.utilization_percent, c.vram_used_bytes, c.vram_total_bytes) for c in readings.cards
    ] == [
        (0, "Tesla V100-SXM2-32GB", 37, 5 * GIB, 32 * GIB),
        (1, "Tesla V100-SXM2-32GB", 0, 1 * GIB, 32 * GIB),
    ]
    assert readings.system_memory == read_system_memory(MEMINFO)


def test_system_memory_reads_llm_servers_real_meminfo():
    meminfo = FIXTURES / "llm-server" / "meminfo"
    fields = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in meminfo.read_text().splitlines()}

    memory = read_system_memory(meminfo)

    assert memory.total_bytes == fields["MemTotal"]
    assert memory.used_bytes == fields["MemTotal"] - fields["MemAvailable"]


def test_system_memory_used_is_total_minus_available_from_meminfo():
    memory = read_system_memory(MEMINFO)

    assert memory.total_bytes == 65842492 * 1024
    assert memory.used_bytes == (65842492 - 52345678) * 1024


def test_vram_used_leaves_out_driver_reserved_memory_like_nvidia_smi():
    source, _ = make_source(FakeCard(vram_used=4 * GIB, vram_reserved=GIB // 2))

    assert source.read().cards[0].vram_used_bytes == 4 * GIB


def test_vram_falls_back_to_the_older_nvml_call_when_v2_is_not_supported():
    source, _ = make_source(FakeCard(vram_used=4 * GIB, supports_memory_v2=False))

    assert source.read().cards[0].vram_used_bytes == 4 * GIB


def test_each_read_asks_nvml_again():
    card = FakeCard(utilization_gpu=10)
    source, _ = make_source(card)
    source.read()
    card.utilization_gpu = 90

    assert source.read().cards[0].utilization_percent == 90


def test_close_shuts_nvml_down():
    source, fake = make_source(FakeCard())
    source.close()

    assert not fake.initialized


def test_nvml_source_satisfies_the_readings_source_interface():
    source, _ = make_source(FakeCard())
    assert isinstance(source, ReadingsSource)


def test_lists_each_cards_gpu_processes_with_name_user_and_command_line_from_proc():
    source, _ = make_source(
        FakeCard(
            processes=[FakeProcess(pid=41822, used_gpu_memory=6 * GIB)],
            samples=[(41822, 74, NOW_US - 200_000)],
        )
    )

    assert source.read().cards[0].processes == (
        GpuProcessReading(
            pid=41822,
            name="python3",
            command_line="python3 train.py --model llama-3-8b",
            user="nathan",
            vram_used_bytes=6 * GIB,
            compute_percent=74,
        ),
    )


def test_a_process_on_both_cards_appears_on_each_with_that_cards_vram():
    source, _ = make_source(
        FakeCard(processes=[FakeProcess(pid=39110, used_gpu_memory=2 * GIB)]),
        FakeCard(processes=[FakeProcess(pid=39110, used_gpu_memory=9 * GIB)]),
    )

    cards = source.read().cards
    assert [(p.pid, p.user, p.vram_used_bytes) for p in cards[0].processes] == [(39110, "ollama", 2 * GIB)]
    assert [(p.pid, p.user, p.vram_used_bytes) for p in cards[1].processes] == [(39110, "ollama", 9 * GIB)]


def test_compute_percent_is_unreported_without_a_sample_in_the_last_second():
    source, _ = make_source(
        FakeCard(
            processes=[FakeProcess(pid=41822), FakeProcess(pid=39110)],
            samples=[(41822, 50, NOW_US - 3_000_000)],  # 3 s old
        )
    )

    assert [p.compute_percent for p in source.read().cards[0].processes] == [None, None]


def test_compute_percent_uses_the_newest_sample_for_each_process():
    source, _ = make_source(
        FakeCard(
            processes=[FakeProcess(pid=41822)],
            samples=[(41822, 10, NOW_US - 900_000), (41822, 60, NOW_US - 100_000)],
        )
    )

    assert source.read().cards[0].processes[0].compute_percent == 60


def test_graphics_processes_are_listed_too_but_only_once():
    source, _ = make_source(
        FakeCard(
            processes=[
                FakeProcess(pid=41822, used_gpu_memory=GIB),
                FakeProcess(pid=41822, used_gpu_memory=GIB, graphics=True),
                FakeProcess(pid=39110, used_gpu_memory=GIB, graphics=True),
            ]
        )
    )

    assert [p.pid for p in source.read().cards[0].processes] == [41822, 39110]


def test_unavailable_vram_counts_as_zero():
    source, _ = make_source(FakeCard(processes=[FakeProcess(pid=41822, used_gpu_memory=None)]))

    assert source.read().cards[0].processes[0].vram_used_bytes == 0


def test_a_process_that_has_already_ended_is_still_listed_by_pid():
    source, _ = make_source(FakeCard(processes=[FakeProcess(pid=99999, used_gpu_memory=GIB)]))

    process = source.read().cards[0].processes[0]
    assert (process.pid, process.name, process.user, process.vram_used_bytes) == (99999, "?", "?", GIB)


def test_reports_temperatures_power_and_clocks_in_the_units_nvidia_smi_shows():
    source, _ = make_source(
        FakeCard(
            gpu_temperature_c=67,
            memory_temperature_c=71,
            power_usage_mw=172_345,
            power_limit_mw=180_000,
            power_limit_min_mw=150_000,
            power_limit_max_mw=300_000,
            sm_clock_mhz=1290,
            memory_clock_mhz=877,
        )
    )

    card = source.read().cards[0]
    assert (card.gpu_temperature_c, card.vram_temperature_c) == (67, 71)
    assert (card.power_draw_watts, card.power_limit_watts) == (172.3, 180.0)
    assert (card.power_limit_min_watts, card.power_limit_max_watts) == (150.0, 300.0)
    assert (card.sm_clock_mhz, card.memory_clock_mhz) == (1290, 877)


def test_thermal_throttle_is_flagged_for_software_or_hardware_thermal_slowdown():
    for reason in (nvmlClocksEventReasonSwThermalSlowdown, nvmlClocksEventReasonHwThermalSlowdown):
        source, _ = make_source(FakeCard(clocks_event_reasons=reason | nvmlClocksEventReasonSwPowerCap))
        assert source.read().cards[0].thermal_throttle is True


def test_slowing_down_for_the_power_limit_is_not_thermal_throttle():
    source, _ = make_source(
        FakeCard(clocks_event_reasons=nvmlClocksEventReasonSwPowerCap | nvmlClocksEventReasonHwSlowdown)
    )

    assert source.read().cards[0].thermal_throttle is False


def test_vram_temperature_is_zero_when_the_card_does_not_report_it():
    source, _ = make_source(FakeCard(memory_temperature_c=None))

    assert source.read().cards[0].vram_temperature_c == 0


def test_each_card_reports_its_boot_power_limit_from_the_boot_file(tmp_path):
    unit = tmp_path / "gpu-power-limit.service"
    unit.write_text(
        "[Service]\nType=oneshot\nExecStart=/usr/bin/nvidia-smi -pm 1\n"
        "ExecStart=/usr/bin/nvidia-smi -i 0 -pl 180\nExecStart=/usr/bin/nvidia-smi -i 1 -pl 250\n"
    )
    source, _ = make_source(FakeCard(power_limit_mw=200_000), FakeCard(power_limit_mw=250_000), boot_unit_path=unit)

    cards = source.read().cards
    assert [(c.power_limit_watts, c.boot_power_limit_watts) for c in cards] == [(200.0, 180.0), (250.0, 250.0)]

    unit.write_text("[Service]\nExecStart=/usr/bin/nvidia-smi -pl 300\n")
    assert [c.boot_power_limit_watts for c in source.read().cards] == [300.0, 300.0]


def test_boot_power_limit_is_unknown_without_the_boot_file():
    source, _ = make_source(FakeCard())

    assert source.read().cards[0].boot_power_limit_watts is None
