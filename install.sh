#!/usr/bin/env bash
# Install or update GPU Task Manager on this Machine.
#
#   sudo ./install.sh            install, or update after `git pull`
#   ./install.sh --dry-run       print what it would do; changes nothing
#
# Safe to run again: it keeps your config file, reinstalls the app from this
# folder and restarts the service.
set -euo pipefail

SERVICE_NAME=gpu-task-manager.service
SERVICE_USER=${SERVICE_USER:-gpu-task-manager}
INSTALL_DIR=${INSTALL_DIR:-/opt/gpu-task-manager}
CONFIG_DIR=${CONFIG_DIR:-/etc/gpu-task-manager}
UNIT_PATH=${UNIT_PATH:-/etc/systemd/system/$SERVICE_NAME}
REPO_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CONFIG_FILE=$CONFIG_DIR/config.toml
VENV=$INSTALL_DIR/venv
MIN_PYTHON=3.11
DRY_RUN=0

say() { printf '==> %s\n' "$*"; }
die() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

# Run a command, or only print it in a dry run.
run() {
    if [[ $DRY_RUN == 1 ]]; then
        printf '+ %s\n' "$*"
    else
        "$@"
    fi
}

# Write stdin to a file with the given mode, or only print it in a dry run.
write_file() {
    local path=$1 mode=$2
    if [[ $DRY_RUN == 1 ]]; then
        printf '+ write %s (mode %s):\n' "$path" "$mode"
        sed 's/^/    /'
    else
        local tmp
        tmp=$(mktemp "$path.XXXXXX")
        cat >"$tmp"
        chmod "$mode" "$tmp"
        mv "$tmp" "$path"
    fi
}

# The config file a first install starts with: the example, reading the real Cards.
render_initial_config() {
    sed 's/^source = "simulated"/source = "nvml"/' "$REPO_DIR/config.example.toml"
}

render_unit() {
    cat <<EOF
# Written by install.sh from $REPO_DIR. Rerun the script instead of editing this file;
# settings belong in $CONFIG_FILE.
[Unit]
Description=GPU Task Manager (web page showing what the Cards are doing)
Wants=network-online.target
After=network-online.target nvidia-persistenced.service

[Service]
Type=simple
User=$SERVICE_USER
Group=$SERVICE_USER
ExecStart=$VENV/bin/python -m gpu_task_manager --config $CONFIG_FILE
Restart=on-failure
RestartSec=5
PrivateTmp=true
ProtectHome=true

[Install]
WantedBy=multi-user.target
EOF
}

check_machine() {
    [[ $DRY_RUN == 1 ]] && return
    [[ $EUID == 0 ]] || die "run it with sudo: sudo ./install.sh"
    command -v systemctl >/dev/null || die "systemd is needed to run the service"
    command -v python3 >/dev/null || die "python3 is needed (sudo apt install python3)"
    python3 -c "import sys; sys.exit(sys.version_info < tuple(map(int, '$MIN_PYTHON'.split('.'))))" \
        || die "Python $MIN_PYTHON or newer is needed; this Machine has $(python3 --version)"
    command -v nvidia-smi >/dev/null \
        || say "Warning: nvidia-smi not found. The page needs the NVIDIA driver to read the Cards."
}

ensure_venv_support() {
    # Ubuntu ships python3 without venv/ensurepip; they come in python3-venv.
    if [[ $DRY_RUN == 0 ]] && python3 -c "import ensurepip, venv" 2>/dev/null; then
        return
    fi
    say "Making sure Python can create virtual environments"
    run apt-get update
    run apt-get install -y python3-venv
}

ensure_service_user() {
    if id -u "$SERVICE_USER" >/dev/null 2>&1; then
        say "Service user $SERVICE_USER already exists"
        return
    fi
    say "Creating service user $SERVICE_USER (no login, no home folder)"
    run useradd --system --user-group --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin "$SERVICE_USER"
}

install_app() {
    say "Installing the app into $VENV"
    run mkdir -p "$INSTALL_DIR"
    if [[ ! -x $VENV/bin/python ]]; then
        run python3 -m venv "$VENV"
    fi
    # The code is owned by root; the service user can run it but not change it.
    # --force-reinstall so a rerun after `git pull` always picks up the new code.
    run "$VENV/bin/pip" install --quiet --disable-pip-version-check --no-cache-dir \
        --force-reinstall "$REPO_DIR"
}

ensure_config() {
    run mkdir -p "$CONFIG_DIR"
    if [[ -f $CONFIG_FILE ]]; then
        say "Keeping your settings in $CONFIG_FILE"
        return
    fi
    say "Writing settings to $CONFIG_FILE (edit it, then rerun the script)"
    render_initial_config | write_file "$CONFIG_FILE" 644
}

install_service() {
    say "Setting up $SERVICE_NAME to start on boot"
    render_unit | write_file "$UNIT_PATH" 644
    run systemctl daemon-reload
    run systemctl enable "$SERVICE_NAME"
    run systemctl restart "$SERVICE_NAME"
}

report() {
    [[ $DRY_RUN == 1 ]] && return
    sleep 2
    if ! systemctl is-active --quiet "$SERVICE_NAME"; then
        journalctl -u "$SERVICE_NAME" -n 30 --no-pager >&2 || true
        die "the service did not start; the log is above"
    fi
    local port address
    port=$("$VENV/bin/python" -c \
        "from pathlib import Path; from gpu_task_manager.config import load_config; print(load_config(Path('$CONFIG_FILE')).port)")
    address=$(hostname -I 2>/dev/null | awk '{print $1}')
    say "Done. Open http://${address:-$(hostname)}:$port from any computer on the home network."
}

main() {
    case ${1:-} in
        --dry-run) DRY_RUN=1 ;;
        "") ;;
        *) die "unknown option: $1 (use --dry-run or nothing)" ;;
    esac

    check_machine
    ensure_venv_support
    ensure_service_user
    install_app
    ensure_config
    # Ticket #6 adds the power limit pieces here, before the service (re)starts:
    #   - install the root-only power limit helper (docs/adr/0001) and the rule
    #     letting $SERVICE_USER run only that helper;
    #   - ask for the power password on first install (keep it on reruns) and
    #     store it where the service can check it.
    install_service
    report
}

# Run only when executed, not when sourced (the tests source it to call one function).
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi
