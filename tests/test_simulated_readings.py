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


def test_simulated_cards_have_example_gpu_processes_with_one_on_both_cards():
    readings = SimulatedReadingsSource(seed=1).read()

    pids_per_card = [{p.pid for p in card.processes} for card in readings.cards]
    assert all(pids_per_card), "every simulated Card has at least one GPU Process"
    shared = pids_per_card[0] & pids_per_card[1]
    assert shared, "one GPU Process uses both Cards"

    pid = next(iter(shared))
    on_card = [next(p for p in card.processes if p.pid == pid) for card in readings.cards]
    assert on_card[0].vram_used_bytes != on_card[1].vram_used_bytes
    assert on_card[0].name == on_card[1].name
    for card in readings.cards:
        for process in card.processes:
            assert process.name and process.user and process.command_line
            assert 0 < process.vram_used_bytes <= card.vram_total_bytes


def test_simulated_compute_percent_is_sometimes_unreported():
    source = SimulatedReadingsSource(seed=1)
    values = [p.compute_percent for _ in range(50) for card in source.read().cards for p in card.processes]

    assert None in values
    reported = [v for v in values if v is not None]
    assert reported and all(0 <= v <= 100 for v in reported)
