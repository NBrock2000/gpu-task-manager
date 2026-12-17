import json
import threading
import urllib.error
import urllib.request

import pytest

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

    def start(source):
        server = make_server(source, host="127.0.0.1", port=0)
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
    }


def test_readings_endpoint_reads_fresh_each_request(serve):
    base = serve(SimulatedReadingsSource(seed=3))
    bodies = [get(base + "/api/readings")[2] for _ in range(5)]
    assert len(set(bodies)) > 1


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
