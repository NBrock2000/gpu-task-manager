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
