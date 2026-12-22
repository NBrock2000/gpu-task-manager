import pytest

from gpu_task_manager.config import load_config


def test_port_defaults_to_7070_without_a_config_file(tmp_path):
    config = load_config(tmp_path / "missing.toml")
    assert config.port == 7070


def test_port_can_be_changed_in_the_config_file(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("port = 8080\n", encoding="utf-8")
    assert load_config(path).port == 8080


def test_host_defaults_to_all_interfaces(tmp_path):
    assert load_config(tmp_path / "missing.toml").host == "0.0.0.0"


def test_readings_source_defaults_to_simulated_cards_for_local_runs(tmp_path):
    assert load_config(tmp_path / "missing.toml").source == "simulated"


def test_readings_source_can_be_set_to_nvml_for_the_real_cards(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('source = "nvml"\n', encoding="utf-8")
    assert load_config(path).source == "nvml"


def test_an_unknown_readings_source_is_refused(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('source = "nvidia-smi"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="source"):
        load_config(path)

def test_temperature_thresholds_default_to_the_spec(tmp_path):
    thresholds = load_config(tmp_path / "missing.toml").temperature_thresholds
    assert (thresholds.gpu.amber_c, thresholds.gpu.red_c) == (75, 85)
    assert (thresholds.vram.amber_c, thresholds.vram.red_c) == (85, 95)


def test_temperature_thresholds_can_be_changed_in_the_config_file(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[temperature.gpu]\namber_c = 70\n\n[temperature.vram]\nred_c = 100\n", encoding="utf-8")
    thresholds = load_config(path).temperature_thresholds
    assert (thresholds.gpu.amber_c, thresholds.gpu.red_c) == (70, 85)
    assert (thresholds.vram.amber_c, thresholds.vram.red_c) == (85, 100)


def test_read_only_mode_is_off_by_default(tmp_path):
    assert load_config(tmp_path / "missing.toml").read_only is False


def test_read_only_mode_can_be_turned_on_in_the_config_file(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("read_only = true\n", encoding="utf-8")
    assert load_config(path).read_only is True


def test_read_only_must_be_true_or_false(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('read_only = "yes"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="read_only"):
        load_config(path)


def test_there_are_no_other_machines_or_allowed_origins_by_default(tmp_path):
    config = load_config(tmp_path / "missing.toml")
    assert config.other_machines == ()
    assert config.allowed_origins == ()


def test_other_machines_are_named_with_their_address_in_the_config_file(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[other_machines]\nPod = "http://gpu-bridge-pod:7070"\nSpare = "http://spare:7070/"\n',
                    encoding="utf-8")
    machines = load_config(path).other_machines
    assert [(m.name, m.address) for m in machines] == [
        ("Pod", "http://gpu-bridge-pod:7070"),
        ("Spare", "http://spare:7070"),
    ]


@pytest.mark.parametrize("value", ['"gpu-bridge-pod:7070"', "7070", '"ftp://pod"'])
def test_an_other_machine_address_must_be_a_web_address(tmp_path, value):
    path = tmp_path / "config.toml"
    path.write_text(f"[other_machines]\nPod = {value}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="other_machines"):
        load_config(path)


def test_allowed_origins_list_the_page_addresses_that_may_read_the_api(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('allowed_origins = ["http://llm-server:7070", "http://100.64.0.5:7070/"]\n', encoding="utf-8")
    assert load_config(path).allowed_origins == ("http://llm-server:7070", "http://100.64.0.5:7070")


@pytest.mark.parametrize("value", ['"http://llm-server:7070"', '["llm-server:7070"]', "[7070]"])
def test_allowed_origins_must_be_a_list_of_web_addresses(tmp_path, value):
    path = tmp_path / "config.toml"
    path.write_text(f"allowed_origins = {value}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="allowed_origins"):
        load_config(path)
