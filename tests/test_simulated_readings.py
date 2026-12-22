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


def test_simulated_cards_report_temperatures_power_and_clocks_within_v100_ranges():
    source = SimulatedReadingsSource(seed=2)
    for _ in range(200):
        for card in source.read().cards:
            assert 25 <= card.gpu_temperature_c < 75
            assert 25 <= card.vram_temperature_c < 85
            assert card.power_limit_min_watts == 150
            assert card.power_limit_max_watts == 300
            assert card.power_limit_min_watts <= card.power_limit_watts <= card.power_limit_max_watts
            assert 0 < card.power_draw_watts <= card.power_limit_watts
            assert 0 < card.sm_clock_mhz <= 1530
            assert 0 < card.memory_clock_mhz <= 877
            assert card.thermal_throttle is False


def test_a_hot_simulated_card_runs_past_the_red_thresholds_and_reports_thermal_throttle():
    source = SimulatedReadingsSource(seed=4, hot_cards=[1])
    for _ in range(50):
        cool, hot = source.read().cards
        assert hot.gpu_temperature_c >= 85
        assert hot.vram_temperature_c >= 95
        assert hot.thermal_throttle is True
        assert cool.thermal_throttle is False


def test_a_busy_simulated_card_held_at_its_power_limit_is_not_thermal_throttling():
    source = SimulatedReadingsSource(seed=5)
    capped = [
        card
        for _ in range(300)
        for card in source.read().cards
        if card.power_draw_watts >= card.power_limit_watts * 0.97
    ]
    assert capped, "expected the simulation to reach the Power limit sometimes"
    assert not any(card.thermal_throttle for card in capped)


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


def test_setting_a_simulated_cards_power_limit_changes_only_that_card():
    source = SimulatedReadingsSource(seed=1)

    source.set_power_limit(1, 250)

    cards = source.read().cards
    assert cards[1].power_limit_watts == 250
    assert cards[0].power_limit_watts == 180
    for _ in range(50):
        assert all(card.power_draw_watts <= card.power_limit_watts for card in source.read().cards)


def test_simulated_cards_start_with_matching_live_and_boot_power_limits():
    cards = SimulatedReadingsSource(seed=1).read().cards

    assert [(c.power_limit_watts, c.boot_power_limit_watts) for c in cards] == [(180, 180), (180, 180)]


def test_a_change_from_the_page_sets_the_simulated_cards_boot_power_limit_too():
    source = SimulatedReadingsSource(seed=1)

    assert source.set_power_limit(1, 250) is None

    cards = source.read().cards
    assert [(c.power_limit_watts, c.boot_power_limit_watts) for c in cards] == [(180, 180), (250, 250)]


def test_a_simulated_manual_change_sets_only_the_live_power_limit():
    source = SimulatedReadingsSource(seed=1, manual_power_limits={0: 220})

    cards = source.read().cards
    assert [(c.power_limit_watts, c.boot_power_limit_watts) for c in cards] == [(220, 180), (180, 180)]


def test_simulated_power_limit_outside_the_cards_range_is_refused():
    import pytest

    from gpu_task_manager.power import PowerLimitError

    source = SimulatedReadingsSource(seed=1)
    with pytest.raises(PowerLimitError, match="between 150 and 300 W"):
        source.set_power_limit(0, 301)
    with pytest.raises(PowerLimitError, match="no Card 5"):
        source.set_power_limit(5, 200)
    assert source.read().cards[0].power_limit_watts == 180
