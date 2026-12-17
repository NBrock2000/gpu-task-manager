"""install.sh, checked without root or systemd: its dry run and the files it would write.

The real install (useradd, systemctl, pip) can only run on the Machine itself.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from gpu_task_manager.config import load_config

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "install.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")


def run_script(tmp_path, *args, env_extra=None):
    env = {
        "PATH": str(Path(BASH).parent),
        "CONFIG_DIR": (tmp_path / "etc").as_posix(),
        "INSTALL_DIR": (tmp_path / "opt").as_posix(),
        "UNIT_PATH": (tmp_path / "gpu-task-manager.service").as_posix(),
        **(env_extra or {}),
    }
    result = subprocess.run(
        [BASH, SCRIPT.as_posix(), *args],
        capture_output=True, text=True, env=env, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def bash_function(name):
    """Source install.sh (which does not run main when sourced) and call one function."""
    result = subprocess.run(
        [BASH, "-c", f'source "{SCRIPT.as_posix()}" && {name}'],
        capture_output=True, text=True, timeout=30, check=True, cwd=REPO,
    )
    return result.stdout


def test_dry_run_changes_nothing(tmp_path):
    run_script(tmp_path, "--dry-run")

    assert list(tmp_path.iterdir()) == []


def test_service_runs_as_an_ordinary_user_and_starts_on_boot(tmp_path):
    out = run_script(tmp_path, "--dry-run")

    assert "useradd --system" in out
    assert "User=gpu-task-manager" in out
    assert f"--config {(tmp_path / 'etc').as_posix()}/config.toml" in out
    assert "WantedBy=multi-user.target" in out
    assert "systemctl enable gpu-task-manager.service" in out
    assert "systemctl restart gpu-task-manager.service" in out


def test_first_install_config_reads_the_real_cards_on_port_7070(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(bash_function("render_initial_config"), encoding="utf-8")

    config = load_config(path)
    assert config.source == "nvml"
    assert config.port == 7070


def test_rerun_keeps_the_existing_config(tmp_path):
    (tmp_path / "etc").mkdir()
    config = tmp_path / "etc" / "config.toml"
    config.write_text("port = 8080\n", encoding="utf-8")

    out = run_script(tmp_path, "--dry-run")

    assert "Keeping your settings" in out
    assert "+ write " + config.as_posix() not in out
    assert config.read_text(encoding="utf-8") == "port = 8080\n"


def test_script_passes_shellcheck():
    shellcheck = shutil.which("shellcheck")
    if shellcheck is None:
        pytest.skip("shellcheck not installed (try: uvx --from shellcheck-py shellcheck install.sh)")
    subprocess.run([shellcheck, SCRIPT.as_posix()], check=True, cwd=REPO)
