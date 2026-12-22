from gpu_task_manager.history import History
from gpu_task_manager.readings import CardReading, Readings, SystemMemoryReading


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class ScriptedSource:
    """Each read() returns the next utilization pair, one per Card."""

    def __init__(self, *utilizations: tuple[int, ...]) -> None:
        self._utilizations = list(utilizations)
        self.reads = 0

    def read(self) -> Readings:
        values = self._utilizations[min(self.reads, len(self._utilizations) - 1)]
        self.reads += 1
        return readings(*values)


def readings(*utilization: int) -> Readings:
    return Readings(
        system_memory=SystemMemoryReading(used_bytes=1, total_bytes=2),
        cards=tuple(
            CardReading(
                index=i,
                name="Tesla V100-SXM2-32GB",
                utilization_percent=u,
                vram_used_bytes=0,
                vram_total_bytes=32,
                gpu_temperature_c=40,
                vram_temperature_c=40,
                power_draw_watts=50.0,
                power_limit_watts=180.0,
                power_limit_min_watts=150.0,
                power_limit_max_watts=300.0,
                boot_power_limit_watts=180.0,
                sm_clock_mhz=135,
                memory_clock_mhz=877,
                thermal_throttle=False,
            )
            for i, u in enumerate(utilization)
        ),
    )


def test_history_records_each_cards_utilization_with_the_sample_time():
    clock = FakeClock(1000.0)
    history = History(ScriptedSource((10, 90), (20, 80)), clock=clock)

    history.sample()
    clock.now = 1001.0
    history.sample()

    assert history.to_json() == {
        "window_seconds": 3600,
        "times": [1000.0, 1001.0],
        "cards": [
            {"index": 0, "utilization_percent": [10, 20]},
            {"index": 1, "utilization_percent": [90, 80]},
        ],
    }


def test_history_keeps_only_the_last_hour():
    clock = FakeClock(0.0)
    history = History(ScriptedSource((50,)), clock=clock)

    for second in range(5000):
        clock.now = float(second)
        history.sample()

    times = history.to_json()["times"]
    assert times[0] == 1400.0  # 4999 - 3600 is exactly an hour old, so it has gone
    assert times[-1] == 4999.0
    assert len(times) == 3600


def test_history_drops_samples_older_than_an_hour_even_when_sampling_is_slow():
    clock = FakeClock(0.0)
    history = History(ScriptedSource((50,)), clock=clock)

    for second in range(0, 5000, 10):
        clock.now = float(second)
        history.sample()

    assert history.to_json()["times"][0] == 1400.0  # 4990 - 3600 = 1390 is too old


def test_history_stays_bounded_in_samples_even_if_the_clock_stands_still():
    history = History(ScriptedSource((50,)), clock=FakeClock(7.0))

    for _ in range(10_000):
        history.sample()

    assert len(history.to_json()["times"]) == 3600


def test_history_since_returns_only_newer_samples():
    clock = FakeClock(1000.0)
    history = History(ScriptedSource((10,), (20,), (30,)), clock=clock)
    for now in (1000.0, 1001.0, 1002.0):
        clock.now = now
        history.sample()

    assert history.to_json(since=1000.0) == {
        "window_seconds": 3600,
        "times": [1001.0, 1002.0],
        "cards": [{"index": 0, "utilization_percent": [20, 30]}],
    }


def test_read_returns_the_latest_sample_without_reading_the_source_again():
    source = ScriptedSource((10,), (20,), (30,))
    history = History(source, clock=FakeClock())
    history.sample()
    history.sample()

    assert history.read() == readings(20)
    assert history.read() == readings(20)
    assert source.reads == 2


def test_read_before_any_sample_takes_one():
    history = History(ScriptedSource((10,)), clock=FakeClock())

    assert history.read() == readings(10)
    assert history.to_json()["times"] == [1000.0]
