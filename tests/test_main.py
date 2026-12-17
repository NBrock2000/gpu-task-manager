import socket

from gpu_task_manager.__main__ import build_server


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
