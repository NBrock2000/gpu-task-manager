import json
import socket
import threading
import urllib.request
from pathlib import Path

from fake_nvml import FakeCard, FakeNvml

from gpu_task_manager.__main__ import build_server

PROC = Path(__file__).parent / "fixtures" / "proc"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_server_listens_on_the_port_from_the_config_file(tmp_path):
    port = free_port()
    config = tmp_path / "config.toml"
    config.write_text(f'host = "127.0.0.1"\nport = {port}\n', encoding="utf-8")

    server = build_server(["--config", str(config)])
    try:
        assert server.server_address[1] == port
    finally:
        server.server_close()


def test_port_flag_overrides_the_config_file(tmp_path):
    port = free_port()
    config = tmp_path / "config.toml"
    config.write_text('host = "127.0.0.1"\nport = 1\n', encoding="utf-8")

    server = build_server(["--config", str(config), "--port", str(port)])
    try:
        assert server.server_address[1] == port
    finally:
        server.server_close()


def get_readings(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/api/readings"
        with urllib.request.urlopen(url, timeout=5) as response:
            return json.loads(response.read())
    finally:
        server.shutdown()
        server.server_close()


def test_config_source_nvml_serves_the_cards_nvml_reports(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('host = "127.0.0.1"\nport = 0\nsource = "nvml"\n', encoding="utf-8")
    fake = FakeNvml([FakeCard(name="Fake V100", utilization_gpu=55)])

    server = build_server(["--config", str(config)], nvml=fake.module(), proc_root=PROC)
    cards = get_readings(server)["cards"]

    assert [(c["name"], c["utilization_percent"]) for c in cards] == [("Fake V100", 55)]


def test_without_a_config_file_the_cards_are_simulated(tmp_path):
    fake = FakeNvml([FakeCard(name="Fake V100")])
    server = build_server(["--config", str(tmp_path / "missing.toml"), "--port", "0"], nvml=fake.module())

    assert not fake.initialized
    assert len(get_readings(server)["cards"]) == 2


def test_source_flag_overrides_the_config_file(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('host = "127.0.0.1"\nport = 0\nsource = "nvml"\n', encoding="utf-8")
    fake = FakeNvml([FakeCard()])

    server = build_server(["--config", str(config), "--source", "simulated"], nvml=fake.module())
    server.server_close()

    assert not fake.initialized


def local_config(tmp_path, extra: str = "") -> str:
    config = tmp_path / "config.toml"
    config.write_text(f'host = "127.0.0.1"\nport = {free_port()}\n{extra}', encoding="utf-8")
    return str(config)


def test_simulate_hot_card_flag_makes_that_simulated_card_overheat(tmp_path):
    server = build_server(["--config", local_config(tmp_path), "--simulate-hot-card", "1"])
    cards = get_readings(server)["cards"]
    assert [card["thermal_throttle"] for card in cards] == [False, True]


def test_temperature_thresholds_from_the_config_file_reach_the_page(tmp_path):
    server = build_server(["--config", local_config(tmp_path, "[temperature.gpu]\namber_c = 60\n")])
    thresholds = get_readings(server)["temperature_thresholds"]
    assert thresholds["gpu"] == {"amber_c": 60, "red_c": 85}
