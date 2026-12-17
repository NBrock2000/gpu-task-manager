from pathlib import Path

from fake_nvml import GIB, FakeCard, FakeNvml, FakeProcess

from gpu_task_manager.nvml import NvmlReadingsSource, read_system_memory
from gpu_task_manager.readings import CardReading, GpuProcessReading, ReadingsSource

FIXTURES = Path(__file__).parent / "fixtures"
PROC = FIXTURES / "proc"
MEMINFO = PROC / "meminfo"
PASSWD = FIXTURES / "passwd"
NOW = 1_800_000_000.0  # seconds, the fake clock
NOW_US = int(NOW * 1_000_000)


def make_source(*cards: FakeCard) -> tuple[NvmlReadingsSource, FakeNvml]:
    fake = FakeNvml(list(cards))
    source = NvmlReadingsSource(nvml=fake.module(), proc_root=PROC, passwd_path=PASSWD, clock=lambda: NOW)
    return source, fake


def test_reports_every_card_nvml_sees_with_its_readings():
    source, _ = make_source(
        FakeCard(utilization_gpu=37, vram_used=5 * GIB),
        FakeCard(utilization_gpu=0, vram_used=1 * GIB),
    )

    readings = source.read()

    assert readings.cards == (
        CardReading(index=0, name="Tesla V100-SXM2-32GB", utilization_percent=37,
                    vram_used_bytes=5 * GIB, vram_total_bytes=32 * GIB),
        CardReading(index=1, name="Tesla V100-SXM2-32GB", utilization_percent=0,
                    vram_used_bytes=1 * GIB, vram_total_bytes=32 * GIB),
    )
    assert readings.system_memory == read_system_memory(MEMINFO)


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
    source, _ = make_source(FakeCard(
        processes=[FakeProcess(pid=41822, used_gpu_memory=6 * GIB)],
        samples=[(41822, 74, NOW_US - 200_000)],
    ))

    assert source.read().cards[0].processes == (
        GpuProcessReading(pid=41822, name="python3", command_line="python3 train.py --model llama-3-8b",
                          user="nathan", vram_used_bytes=6 * GIB, compute_percent=74),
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
    source, _ = make_source(FakeCard(
        processes=[FakeProcess(pid=41822), FakeProcess(pid=39110)],
        samples=[(41822, 50, NOW_US - 3_000_000)],  # 3 s old
    ))

    assert [p.compute_percent for p in source.read().cards[0].processes] == [None, None]


def test_compute_percent_uses_the_newest_sample_for_each_process():
    source, _ = make_source(FakeCard(
        processes=[FakeProcess(pid=41822)],
        samples=[(41822, 10, NOW_US - 900_000), (41822, 60, NOW_US - 100_000)],
    ))

    assert source.read().cards[0].processes[0].compute_percent == 60


def test_graphics_processes_are_listed_too_but_only_once():
    source, _ = make_source(FakeCard(processes=[
        FakeProcess(pid=41822, used_gpu_memory=GIB),
        FakeProcess(pid=41822, used_gpu_memory=GIB, graphics=True),
        FakeProcess(pid=39110, used_gpu_memory=GIB, graphics=True),
    ]))

    assert [p.pid for p in source.read().cards[0].processes] == [41822, 39110]


def test_unavailable_vram_counts_as_zero():
    source, _ = make_source(FakeCard(processes=[FakeProcess(pid=41822, used_gpu_memory=None)]))

    assert source.read().cards[0].processes[0].vram_used_bytes == 0


def test_a_process_that_has_already_ended_is_still_listed_by_pid():
    source, _ = make_source(FakeCard(processes=[FakeProcess(pid=99999, used_gpu_memory=GIB)]))

    process = source.read().cards[0].processes[0]
    assert (process.pid, process.name, process.user, process.vram_used_bytes) == (99999, "?", "?", GIB)
