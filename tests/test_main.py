import json
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from fake_nvml import FakeCard, FakeNvml

from gpu_task_manager.__main__ import SIMULATED_POWER_PASSWORD, build_server, start_up
from gpu_task_manager.power_password import hash_power_password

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


def test_simulate_manual_power_limit_flag_changes_only_that_cards_live_limit(tmp_path):
    server = build_server(["--config", local_config(tmp_path), "--simulate-manual-power-limit", "1:250"])
    cards = get_readings(server)["cards"]
    assert [(c["power_limit_watts"], c["boot_power_limit_watts"]) for c in cards] == [(180, 180), (250, 180)]


def test_temperature_thresholds_from_the_config_file_reach_the_page(tmp_path):
    server = build_server(["--config", local_config(tmp_path, "[temperature.gpu]\namber_c = 60\n")])
    thresholds = get_readings(server)["temperature_thresholds"]
    assert thresholds["gpu"] == {"amber_c": 60, "red_c": 85}


def post_power_limit(server, card, watts, password):
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_address[1]}/api/power-limit",
        data=json.dumps({"card": card, "watts": watts, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def serving(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_simulated_cards_power_limit_can_be_set_with_the_simulated_power_password(tmp_path):
    server = serving(build_server(["--config", local_config(tmp_path)]))
    try:
        status, _ = post_power_limit(server, 1, 250, SIMULATED_POWER_PASSWORD)
        assert status == 200
        url = f"http://127.0.0.1:{server.server_address[1]}/api/readings"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with urllib.request.urlopen(url, timeout=5) as response:
                cards = json.loads(response.read())["cards"]
            if cards[1]["power_limit_watts"] == 250:
                break
            time.sleep(0.05)
        assert [card["power_limit_watts"] for card in cards] == [180, 250]
    finally:
        server.shutdown()
        server.server_close()


def test_the_power_password_file_next_to_the_config_file_is_used(tmp_path):
    (tmp_path / "power-password").write_text(hash_power_password("from the file") + "\n", encoding="utf-8")
    server = serving(build_server(["--config", local_config(tmp_path)]))
    try:
        assert post_power_limit(server, 0, 200, SIMULATED_POWER_PASSWORD)[0] == 401
        assert post_power_limit(server, 0, 200, "from the file")[0] == 200
    finally:
        server.shutdown()
        server.server_close()


def test_real_cards_without_a_power_password_cannot_be_changed(tmp_path):
    config = local_config(tmp_path, 'source = "nvml"\n')
    server = serving(build_server(["--config", config], nvml=FakeNvml([FakeCard()]).module(), proc_root=PROC))
    try:
        status, body = post_power_limit(server, 0, 200, SIMULATED_POWER_PASSWORD)
        assert status == 503
        assert "install.sh" in body["error"]
    finally:
        server.shutdown()
        server.server_close()


def get_json(server, path):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}{path}", timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_read_only_flag_refuses_power_limit_changes_on_simulated_cards(tmp_path):
    startup = start_up(["--config", local_config(tmp_path), "--read-only"])
    server = serving(startup.server)
    try:
        assert startup.simulated_power_password is None
        status, body = post_power_limit(server, 1, 250, SIMULATED_POWER_PASSWORD)
        assert status == 403
        assert "read-only" in body["error"]
        assert get_json(server, "/api/power-unlock")[0] == 403
        status, readings = get_json(server, "/api/readings")
        assert readings["read_only"] is True
        assert [card["power_limit_watts"] for card in readings["cards"]] == [180, 180]
    finally:
        server.shutdown()
        server.server_close()


def test_read_only_setting_in_the_config_file_turns_read_only_mode_on(tmp_path):
    server = build_server(["--config", local_config(tmp_path, "read_only = true\n")])
    assert get_readings(server)["read_only"] is True


def test_read_only_real_cards_start_without_a_power_password_file_or_the_helper(tmp_path, monkeypatch):
    import gpu_task_manager.__main__ as main_module

    def no_helper(*args, **kwargs):
        raise AssertionError("read-only mode must never set up the helper")

    def no_password_file(*args, **kwargs):
        raise AssertionError("read-only mode must not read the power password file")

    monkeypatch.setattr(main_module, "SudoHelperPowerLimitSetter", no_helper)
    monkeypatch.setattr(main_module, "read_power_password_hash", no_password_file)
    config = local_config(tmp_path, 'source = "nvml"\n')
    server = serving(
        build_server(
            ["--config", config, "--read-only"], nvml=FakeNvml([FakeCard(name="Fake RTX")]).module(), proc_root=PROC
        )
    )
    try:
        status, body = post_power_limit(server, 0, 200, "anything")
        assert status == 403
        assert "read-only" in body["error"]
        status, readings = get_json(server, "/api/readings")
        assert readings["read_only"] is True
        assert [card["name"] for card in readings["cards"]] == ["Fake RTX"]
    finally:
        server.shutdown()
        server.server_close()


def test_other_machines_and_allowed_origins_from_the_config_file_reach_the_server(tmp_path):
    server = build_server(
        [
            "--config",
            local_config(
                tmp_path,
                'allowed_origins = ["http://llm-server:7070"]\n[other_machines]\nPod = "http://gpu-bridge-pod:7070"\n',
            ),
        ]
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_address[1]}/api/readings", headers={"Origin": "http://llm-server:7070"}
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            allow_origin = response.headers["Access-Control-Allow-Origin"]
            readings = json.loads(response.read())
    finally:
        server.shutdown()
        server.server_close()

    assert readings["other_machines"] == [{"name": "Pod", "address": "http://gpu-bridge-pod:7070"}]
    assert allow_origin == "http://llm-server:7070"
