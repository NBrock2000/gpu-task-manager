from gpu_task_manager.readings import ReadingsSource
from gpu_task_manager.simulated import SimulatedReadingsSource

GIB = 1024**3


def test_simulated_source_reports_two_v100_cards():
    readings = SimulatedReadingsSource().read()

    assert [card.index for card in readings.cards] == [0, 1]
    for card in readings.cards:
        assert card.name == "Tesla V100-SXM2-32GB"
        assert card.vram_total_bytes == 32 * GIB


def test_simulated_readings_stay_within_physical_bounds():
    source = SimulatedReadingsSource(seed=1)
    for _ in range(200):
        readings = source.read()
        assert 0 < readings.system_memory.used_bytes <= readings.system_memory.total_bytes
        for card in readings.cards:
            assert 0 <= card.utilization_percent <= 100
            assert 0 <= card.vram_used_bytes <= card.vram_total_bytes


def test_simulated_readings_change_between_reads():
    source = SimulatedReadingsSource(seed=1)
    first = source.read()
    later = [source.read() for _ in range(5)]

    assert any(r.cards[0].utilization_percent != first.cards[0].utilization_percent for r in later)


def test_simulated_source_satisfies_the_readings_source_interface():
    source: ReadingsSource = SimulatedReadingsSource()
    assert isinstance(source, ReadingsSource)
