from pathlib import Path

from fake_nvml import GIB, FakeCard, FakeNvml

from gpu_task_manager.nvml import NvmlReadingsSource, read_system_memory
from gpu_task_manager.readings import CardReading, ReadingsSource

MEMINFO = Path(__file__).parent / "fixtures" / "meminfo"


def make_source(*cards: FakeCard) -> tuple[NvmlReadingsSource, FakeNvml]:
    fake = FakeNvml(list(cards))
    return NvmlReadingsSource(nvml=fake.module(), meminfo_path=MEMINFO), fake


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
