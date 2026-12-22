"""install.sh, checked without root or systemd: its dry run and the files it would write.

The real install (useradd, systemctl, pip) can only run on the Machine itself.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from gpu_task_manager.config import load_config
from gpu_task_manager.power import HELPER_PATH
from gpu_task_manager.power_password import check_power_password, hash_power_password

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
        "HELPER_DIR": (tmp_path / "libexec").as_posix(),
        "SUDOERS_FILE": (tmp_path / "sudoers.d" / "gpu-task-manager").as_posix(),
        **(env_extra or {}),
    }
    result = subprocess.run(
        [BASH, SCRIPT.as_posix(), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def bash_function(name, env=None, stdin=None, check=True):
    """Source install.sh (which does not run main when sourced) and call one function."""
    result = subprocess.run(
        [BASH, "-c", f'source "{SCRIPT.as_posix()}" && {name}'],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        cwd=REPO,
        env=None if env is None else {"PATH": os.environ["PATH"], **env},
        input=stdin,
    )
    if check:
        assert result.returncode == 0, result.stderr
    return result if not check else result.stdout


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


def test_default_helper_location_is_where_the_service_runs_it():
    out = bash_function('printf "%s" "$HELPER_PATH"')

    assert out == HELPER_PATH


def test_dry_run_installs_the_power_limit_helper_root_owned_outside_the_clone(tmp_path):
    out = run_script(tmp_path, "--dry-run")

    helper = (tmp_path / "libexec" / "set-power-limit").as_posix()
    line = next(line for line in out.splitlines() if line.endswith(f" {helper}"))
    assert line.startswith("+ install -o root -g root -m 755 ")
    assert line.endswith(f"/helper/set_power_limit.py {helper}")


def test_dry_run_lets_only_the_service_user_run_only_the_helper(tmp_path):
    out = run_script(tmp_path, "--dry-run")

    helper = (tmp_path / "libexec" / "set-power-limit").as_posix()
    sudoers = (tmp_path / "sudoers.d" / "gpu-task-manager").as_posix()
    assert f"write {sudoers} (mode 440" in out
    assert "visudo -c" in out
    rules = [line.strip() for line in out.splitlines() if "NOPASSWD" in line]
    assert rules == [f"gpu-task-manager ALL=(root) NOPASSWD: {helper}"]


def test_power_pieces_are_installed_before_the_service_restarts(tmp_path):
    out = run_script(tmp_path, "--dry-run")

    restart = out.index("systemctl restart")
    assert out.index("set-power-limit") < restart
    assert out.index("NOPASSWD") < restart
    assert out.index("power password") < restart


def test_first_install_asks_for_the_power_password(tmp_path):
    out = run_script(tmp_path, "--dry-run")

    password_file = (tmp_path / "etc" / "power-password").as_posix()
    assert f"+ ask for the power password; write its hash to {password_file}" in out


def test_rerun_keeps_the_power_password_unless_asked_to_change_it(tmp_path):
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "power-password").write_text("scrypt$kept\n", encoding="utf-8")

    kept = run_script(tmp_path, "--dry-run")
    changed = run_script(tmp_path, "--dry-run", "--change-power-password")

    assert "Keeping the power password" in kept
    assert "ask for the power password" not in kept
    assert "ask for the power password" in changed
    assert (tmp_path / "etc" / "power-password").read_text(encoding="utf-8") == "scrypt$kept\n"


def install_env(tmp_path):
    return {
        "CONFIG_DIR": (tmp_path / "etc").as_posix(),
        "SUDOERS_FILE": (tmp_path / "sudoers.d" / "gpu-task-manager").as_posix(),
        "APP_PYTHON": Path(sys.executable).as_posix(),
    }


# chown needs root; record it instead.
NO_CHOWN = 'chown() { printf "chown %s\\n" "$*"; }; '


def test_typed_power_password_is_stored_only_as_a_slow_hash_the_service_can_read(tmp_path):
    (tmp_path / "etc").mkdir()

    out = bash_function(
        NO_CHOWN + "ensure_power_password", env=install_env(tmp_path), stdin="open sesame\nopen sesame\n"
    )

    stored = (tmp_path / "etc" / "power-password").read_text(encoding="utf-8")
    assert "open sesame" not in stored
    assert check_power_password("open sesame", stored.strip())
    assert "chown root:gpu-task-manager" in out


def test_power_password_must_be_typed_the_same_twice(tmp_path):
    (tmp_path / "etc").mkdir()

    bash_function(NO_CHOWN + "ensure_power_password", env=install_env(tmp_path), stdin="first\nsecond\nfinal\nfinal\n")

    stored = (tmp_path / "etc" / "power-password").read_text(encoding="utf-8").strip()
    assert check_power_password("final", stored)


def test_no_power_password_typed_stops_the_install(tmp_path):
    (tmp_path / "etc").mkdir()

    result = bash_function(NO_CHOWN + "ensure_power_password", env=install_env(tmp_path), stdin="", check=False)

    assert result.returncode != 0
    assert not (tmp_path / "etc" / "power-password").exists()


def test_existing_power_password_is_kept_on_a_real_rerun(tmp_path):
    (tmp_path / "etc").mkdir()
    stored = hash_power_password("old")
    (tmp_path / "etc" / "power-password").write_text(stored + "\n", encoding="utf-8")

    bash_function(NO_CHOWN + "ensure_power_password", env=install_env(tmp_path), stdin="new\nnew\n")

    assert (tmp_path / "etc" / "power-password").read_text(encoding="utf-8") == stored + "\n"


def test_a_sudo_rule_visudo_rejects_is_never_installed(tmp_path):
    (tmp_path / "sudoers.d").mkdir()
    fake_visudo = 'visudo() { echo "parse error" >&2; return 1; }; '

    result = bash_function(NO_CHOWN + fake_visudo + "install_sudo_rule", env=install_env(tmp_path), check=False)

    assert result.returncode != 0
    assert list((tmp_path / "sudoers.d").iterdir()) == []


def test_a_sudo_rule_visudo_accepts_is_installed(tmp_path):
    (tmp_path / "sudoers.d").mkdir()
    log = (tmp_path / "visudo.log").as_posix()
    fake_visudo = f'visudo() {{ echo "visudo $*" >>"{log}"; }}; '

    bash_function(NO_CHOWN + fake_visudo + "install_sudo_rule", env=install_env(tmp_path))

    rule = (tmp_path / "sudoers.d" / "gpu-task-manager").read_text(encoding="utf-8")
    assert "visudo -cf" in (tmp_path / "visudo.log").read_text(encoding="utf-8")
    assert "gpu-task-manager ALL=(root) NOPASSWD: /usr/local/libexec/gpu-task-manager/set-power-limit" in rule
    assert list((tmp_path / "sudoers.d").iterdir()) == [tmp_path / "sudoers.d" / "gpu-task-manager"]


def test_script_passes_shellcheck():
    shellcheck = shutil.which("shellcheck")
    if shellcheck is None:
        pytest.skip("shellcheck not installed (try: uvx --from shellcheck-py shellcheck install.sh)")
    subprocess.run([shellcheck, SCRIPT.as_posix()], check=True, cwd=REPO)
