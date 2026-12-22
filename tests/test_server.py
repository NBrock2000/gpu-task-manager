import dataclasses
import json
import threading
import urllib.error
import urllib.request

import pytest

from gpu_task_manager.config import OtherMachine, TemperatureThresholds, Threshold
from gpu_task_manager.readings import CardReading, GpuProcessReading, Readings, SystemMemoryReading
from gpu_task_manager.server import make_server
from gpu_task_manager.simulated import SimulatedReadingsSource


class FixedReadingsSource:
    def __init__(self, readings: Readings) -> None:
        self.readings = readings

    def read(self) -> Readings:
        return self.readings


FIXED = Readings(
    system_memory=SystemMemoryReading(used_bytes=12, total_bytes=64),
    cards=(
        CardReading(
            index=0,
            name="Tesla V100-SXM2-32GB",
            utilization_percent=42,
            vram_used_bytes=8,
            vram_total_bytes=32,
            gpu_temperature_c=61,
            vram_temperature_c=64,
            power_draw_watts=142.5,
            power_limit_watts=180.0,
            power_limit_min_watts=150.0,
            power_limit_max_watts=300.0,
            boot_power_limit_watts=250.0,
            sm_clock_mhz=1530,
            memory_clock_mhz=877,
            thermal_throttle=False,
            processes=(
                GpuProcessReading(
                    pid=4242,
                    name="python3",
                    command_line="python3 train.py",
                    user="nathan",
                    vram_used_bytes=6,
                    compute_percent=None,
                ),
            ),
        ),
    ),
)


@pytest.fixture
def serve():
    servers = []

    def start(source, **options):
        server = make_server(source, host="127.0.0.1", port=0, **options)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def get(url):
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.headers.get("Content-Type"), response.read()


def test_readings_endpoint_returns_the_sources_snapshot_as_json(serve):
    base = serve(FixedReadingsSource(FIXED))
    status, content_type, body = get(base + "/api/readings")

    assert status == 200
    assert content_type.startswith("application/json")
    assert json.loads(body) == {
        "system_memory": {"used_bytes": 12, "total_bytes": 64},
        "cards": [
            {
                "index": 0,
                "name": "Tesla V100-SXM2-32GB",
                "utilization_percent": 42,
                "vram_used_bytes": 8,
                "vram_total_bytes": 32,
                "gpu_temperature_c": 61,
                "vram_temperature_c": 64,
                "power_draw_watts": 142.5,
                "power_limit_watts": 180.0,
                "power_limit_min_watts": 150.0,
                "power_limit_max_watts": 300.0,
                "boot_power_limit_watts": 250.0,
                "sm_clock_mhz": 1530,
                "memory_clock_mhz": 877,
                "thermal_throttle": False,
                "processes": [
                    {
                        "pid": 4242,
                        "name": "python3",
                        "command_line": "python3 train.py",
                        "user": "nathan",
                        "vram_used_bytes": 6,
                        "compute_percent": None,
                    }
                ],
            }
        ],
        "temperature_thresholds": {
            "gpu": {"amber_c": 75, "red_c": 85},
            "vram": {"amber_c": 85, "red_c": 95},
        },
        "read_only": False,
        "other_machines": [],
    }


def test_readings_endpoint_carries_the_temperature_thresholds_it_was_given(serve):
    thresholds = TemperatureThresholds(gpu=Threshold(amber_c=70, red_c=80), vram=Threshold(amber_c=90, red_c=100))
    server_url = serve(FixedReadingsSource(FIXED), temperature_thresholds=thresholds)
    body = json.loads(get(server_url + "/api/readings")[2])

    assert body["temperature_thresholds"] == {
        "gpu": {"amber_c": 70, "red_c": 80},
        "vram": {"amber_c": 90, "red_c": 100},
    }


def test_readings_endpoint_tells_the_page_when_the_app_is_read_only(serve):
    server_url = serve(FixedReadingsSource(FIXED), read_only=True)
    assert json.loads(get(server_url + "/api/readings")[2])["read_only"] is True


def test_readings_endpoint_names_the_other_machines_the_page_should_show(serve):
    pod = OtherMachine(name="Pod", address="http://gpu-bridge-pod:7070")
    server_url = serve(FixedReadingsSource(FIXED), other_machines=(pod,))
    body = json.loads(get(server_url + "/api/readings")[2])
    assert body["other_machines"] == [{"name": "Pod", "address": "http://gpu-bridge-pod:7070"}]


def get_from(url, origin):
    request = urllib.request.Request(url, headers={"Origin": origin})
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.headers


@pytest.mark.parametrize("path", ["/api/readings", "/api/history"])
def test_an_allowed_page_address_may_read_readings_and_history_from_a_browser(serve, path):
    server_url = serve(FixedReadingsSource(FIXED), allowed_origins=("http://llm-server:7070",))
    headers = get_from(server_url + path, "http://llm-server:7070")
    assert headers["Access-Control-Allow-Origin"] == "http://llm-server:7070"
    assert "Origin" in headers["Vary"]


@pytest.mark.parametrize("path", ["/api/readings", "/api/history"])
def test_any_other_page_address_gets_no_cors_headers(serve, path):
    server_url = serve(FixedReadingsSource(FIXED), allowed_origins=("http://llm-server:7070",))
    headers = get_from(server_url + path, "http://evil.example")
    assert headers["Access-Control-Allow-Origin"] is None
    assert "Origin" in headers["Vary"]


def test_without_allowed_origins_no_page_address_gets_cors_headers(serve):
    server_url = serve(FixedReadingsSource(FIXED))
    assert get_from(server_url + "/api/readings", "http://llm-server:7070")["Access-Control-Allow-Origin"] is None


def test_allowed_origins_do_not_open_up_the_page_or_power_unlock(serve):
    server_url = serve(FixedReadingsSource(FIXED), allowed_origins=("http://llm-server:7070",))
    assert get_from(server_url + "/", "http://llm-server:7070")["Access-Control-Allow-Origin"] is None
    assert get_from(server_url + "/api/power-unlock", "http://llm-server:7070")["Access-Control-Allow-Origin"] is None


class CountingSource:
    """Utilization 0, 1, 2, ... on successive reads; tells waiters after each read."""

    def __init__(self) -> None:
        self.reads = 0
        self.read_happened = threading.Condition()

    def read(self) -> Readings:
        with self.read_happened:
            utilization = self.reads
            self.reads += 1
            self.read_happened.notify_all()
        card = dataclasses.replace(FIXED.cards[0], utilization_percent=utilization)
        return dataclasses.replace(FIXED, cards=(card,))

    def wait_for_reads(self, count: int) -> None:
        with self.read_happened:
            assert self.read_happened.wait_for(lambda: self.reads >= count, timeout=5)


def test_readings_endpoint_serves_the_latest_sample_rather_than_reading_per_request(serve):
    source = CountingSource()
    base = serve(source, sample_interval_seconds=3600)

    bodies = {get(base + "/api/readings")[2] for _ in range(5)}

    assert len(bodies) == 1
    assert source.reads == 1


def test_server_samples_on_its_own_about_once_a_second_with_no_page_open(serve):
    source = CountingSource()
    serve(source, sample_interval_seconds=0.001)

    source.wait_for_reads(5)


def test_server_stops_sampling_when_closed():
    source = CountingSource()
    server = make_server(source, host="127.0.0.1", port=0, sample_interval_seconds=0.001)
    source.wait_for_reads(3)
    server.server_close()
    reads_at_close = source.reads

    # The sampler thread has been joined, so no read can land after close.
    for thread in threading.enumerate():
        assert thread.name != "gpu-task-manager-sampler"
    assert source.reads == reads_at_close


def test_history_endpoint_returns_each_cards_utilization_history(serve):
    clock = iter([1000.0, 1001.0, 1002.0])
    source = CountingSource()
    base = serve(source, sample_interval_seconds=0.001, clock=lambda: next(clock, 1002.0))
    source.wait_for_reads(3)

    status, content_type, body = get(base + "/api/history")

    assert status == 200
    assert content_type.startswith("application/json")
    history = json.loads(body)
    assert history["window_seconds"] == 3600
    assert history["times"][:3] == [1000.0, 1001.0, 1002.0]
    assert history["cards"][0]["index"] == 0
    assert history["cards"][0]["utilization_percent"][:3] == [0, 1, 2]


def test_history_endpoint_since_returns_only_newer_samples(serve):
    clock = iter([1000.0, 1001.0, 1002.0])
    source = CountingSource()
    base = serve(source, sample_interval_seconds=0.001, clock=lambda: next(clock, 1002.0))
    source.wait_for_reads(3)

    _, _, body = get(base + "/api/history?since=1000.5")

    history = json.loads(body)
    assert history["times"][0] == 1001.0
    assert history["cards"][0]["utilization_percent"][0] == 1


def test_history_endpoint_rejects_a_since_that_is_not_a_number(serve):
    base = serve(FixedReadingsSource(FIXED))
    with pytest.raises(urllib.error.HTTPError) as error:
        get(base + "/api/history?since=soon")
    assert error.value.code == 400


def test_root_serves_the_page_with_its_script(serve):
    base = serve(FixedReadingsSource(FIXED))
    status, content_type, body = get(base + "/")

    assert status == 200
    assert content_type.startswith("text/html")
    assert b"GPU Task Manager" in body
    assert b'src="app.js"' in body


def test_built_page_script_is_served_as_javascript(serve):
    base = serve(FixedReadingsSource(FIXED))
    status, content_type, _ = get(base + "/app.js")
    assert status == 200
    assert content_type.startswith("text/javascript")


def test_unknown_paths_are_not_found(serve):
    base = serve(FixedReadingsSource(FIXED))
    for path in ["/nope", "/../pyproject.toml", "/%2e%2e/pyproject.toml", "/render.js/x"]:
        with pytest.raises(urllib.error.HTTPError) as error:
            get(base + path)
        assert error.value.code == 404
