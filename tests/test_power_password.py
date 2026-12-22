import subprocess
import sys
import threading
import time

from gpu_task_manager.power_password import (
    PowerPasswordChecks,
    check_power_password,
    hash_power_password,
    read_power_password_hash,
)


def test_the_right_password_matches_its_hash():
    stored = hash_power_password("correct horse")

    assert check_power_password("correct horse", stored)


def test_a_wrong_or_empty_password_does_not_match():
    stored = hash_power_password("correct horse")

    assert not check_power_password("Correct horse", stored)
    assert not check_power_password("", stored)


def test_the_hash_is_salted_and_does_not_contain_the_password():
    first = hash_power_password("correct horse")
    second = hash_power_password("correct horse")

    assert first != second
    assert "correct horse" not in first
    assert first.startswith("scrypt$")


def test_a_damaged_hash_matches_nothing():
    assert not check_power_password("x", "")
    assert not check_power_password("x", "scrypt$nonsense")
    assert not check_power_password("x", "plain-text-password")


def test_reads_the_hash_file_or_none_when_there_is_no_password(tmp_path):
    path = tmp_path / "power-password"
    assert read_power_password_hash(path) is None

    stored = hash_power_password("pw")
    path.write_text(stored + "\n", encoding="utf-8")
    assert read_power_password_hash(path) == stored


def test_only_one_power_password_check_runs_at_a_time():
    # Each real check takes about 16 MB; many at once could run the Machine out of memory.
    running = []
    most_at_once = []
    lock = threading.Lock()

    def slow_check(password, stored):
        with lock:
            running.append(password)
            most_at_once.append(len(running))
        time.sleep(0.02)
        with lock:
            running.remove(password)
        return password == "right"

    checks = PowerPasswordChecks("stored", check=slow_check, max_wrong=1000)
    threads = [threading.Thread(target=checks.check, args=("right" if i % 2 else "wrong",)) for i in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert len(most_at_once) == 10
    assert max(most_at_once) == 1


def test_command_line_hashes_the_first_line_of_stdin():
    # install.sh pipes the typed password in, so it never appears in a process list.
    result = subprocess.run(
        [sys.executable, "-m", "gpu_task_manager.power_password"],
        input="s3cret pass\n",
        capture_output=True,
        text=True,
        check=True,
    )

    assert check_power_password("s3cret pass", result.stdout.strip())
    assert "s3cret" not in result.stdout
