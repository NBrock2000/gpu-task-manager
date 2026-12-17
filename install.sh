#!/usr/bin/env bash
# Install or update GPU Task Manager on this Machine.
#
#   sudo ./install.sh            install, or update after `git pull`
#   ./install.sh --dry-run       print what it would do; changes nothing
#   sudo ./install.sh --change-power-password
#                                also ask for a new power password
#
# Safe to run again: it keeps your config file and power password, reinstalls
# the app from this folder and restarts the service.
set -euo pipefail

SERVICE_NAME=gpu-task-manager.service
SERVICE_USER=${SERVICE_USER:-gpu-task-manager}
INSTALL_DIR=${INSTALL_DIR:-/opt/gpu-task-manager}
CONFIG_DIR=${CONFIG_DIR:-/etc/gpu-task-manager}
UNIT_PATH=${UNIT_PATH:-/etc/systemd/system/$SERVICE_NAME}
# The root-only Power limit helper (docs/adr/0001) and the sudo rule for it.
# The service runs it from this exact path (gpu_task_manager/power.py HELPER_PATH).
HELPER_DIR=${HELPER_DIR:-/usr/local/libexec/gpu-task-manager}
SUDOERS_FILE=${SUDOERS_FILE:-/etc/sudoers.d/gpu-task-manager}
REPO_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CONFIG_FILE=$CONFIG_DIR/config.toml
# The service looks for the power password's hash next to its config file.
POWER_PASSWORD_FILE=$CONFIG_DIR/power-password
HELPER_PATH=$HELPER_DIR/set-power-limit
VENV=$INSTALL_DIR/venv
APP_PYTHON=${APP_PYTHON:-$VENV/bin/python}
MIN_PYTHON=3.11
DRY_RUN=0
CHANGE_POWER_PASSWORD=0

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

# Write stdin to a file with the given mode (and owner, e.g. root:group), or only
# print it in a dry run. The file appears in one step, already with its mode.
write_file() {
    local path=$1 mode=$2 owner=${3:-}
    if [[ $DRY_RUN == 1 ]]; then
        printf '+ write %s (mode %s%s):\n' "$path" "$mode" "${owner:+, owner $owner}"
        sed 's/^/    /'
    else
        local tmp
        tmp=$(mktemp "$path.XXXXXX")
        cat >"$tmp"
        chmod "$mode" "$tmp"
        if [[ -n $owner ]]; then
            chown "$owner" "$tmp"
        fi
        mv "$tmp" "$path"
    fi
}

# The config file a first install starts with: the example, reading the real Cards.
render_initial_config() {
    sed 's/^source = "simulated"/source = "nvml"/' "$REPO_DIR/config.example.toml"
}

# Only the service user, only as root, only the helper. The helper itself refuses
# anything but "Card index + whole watts" within that Card's range.
render_sudoers() {
    cat <<EOF
# Written by install.sh from $REPO_DIR. Lets the GPU Task Manager service set a
# Card's Power limit through its helper, and nothing else (docs/adr/0001).
$SERVICE_USER ALL=(root) NOPASSWD: $HELPER_PATH
EOF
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
    command -v visudo >/dev/null || die "sudo is needed for the Power limit helper (sudo apt install sudo)"
    # The helper runs with the system Python, which only root can change.
    [[ -x /usr/bin/python3 ]] || die "/usr/bin/python3 is needed for the Power limit helper"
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

install_power_limit_helper() {
    say "Installing the Power limit helper at $HELPER_PATH (root-only, outside this folder)"
    run install -d -o root -g root -m 755 "$HELPER_DIR"
    run install -o root -g root -m 755 "$REPO_DIR/helper/set_power_limit.py" "$HELPER_PATH"
}

install_sudo_rule() {
    say "Letting $SERVICE_USER run only the Power limit helper as root ($SUDOERS_FILE)"
    if [[ $DRY_RUN == 1 ]]; then
        printf '+ visudo -cf <new rule>, then:\n'
        render_sudoers | write_file "$SUDOERS_FILE" 440 root:root
        return
    fi
    # sudo ignores files in sudoers.d whose name has a dot, so the temporary file is
    # never live; a rule visudo rejects is never installed (it could lock out sudo).
    local tmp
    tmp=$(mktemp "$SUDOERS_FILE.XXXXXX")
    render_sudoers >"$tmp"
    chmod 440 "$tmp"
    chown root:root "$tmp"
    if ! visudo -cf "$tmp" >/dev/null; then
        rm -f "$tmp"
        die "visudo rejected the sudo rule for the Power limit helper; nothing was changed"
    fi
    mv "$tmp" "$SUDOERS_FILE"
}

# Read the power password twice from the person running the script.
ask_power_password() {
    local password confirm
    while true; do
        read -rsp "Power password (needed to change a Power limit from the page): " password \
            || die "no power password given"
        printf '\n' >&2
        if [[ -z $password ]]; then
            printf "The power password can't be empty.\n" >&2
            continue
        fi
        read -rsp "Type it again: " confirm || die "no power password given"
        printf '\n' >&2
        if [[ $password == "$confirm" ]]; then
            printf '%s\n' "$password"
            return
        fi
        printf "They didn't match; try again.\n" >&2
    done
}

ensure_power_password() {
    if [[ -f $POWER_PASSWORD_FILE && $CHANGE_POWER_PASSWORD == 0 ]]; then
        say "Keeping the power password (rerun with --change-power-password to change it)"
        return
    fi
    if [[ $DRY_RUN == 1 ]]; then
        printf '+ ask for the power password; write its hash to %s (mode 640, owner root:%s)\n' \
            "$POWER_PASSWORD_FILE" "$SERVICE_USER"
        return
    fi
    say "Setting the power password"
    local password hash
    password=$(ask_power_password)
    # Only a salted scrypt hash is stored. The password goes in on stdin, never on
    # a command line. The service can read the file but not change it.
    hash=$(printf '%s\n' "$password" | "$APP_PYTHON" -m gpu_task_manager.power_password)
    printf '%s\n' "$hash" | write_file "$POWER_PASSWORD_FILE" 640 "root:$SERVICE_USER"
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
    local option
    for option in "$@"; do
        case $option in
            --dry-run) DRY_RUN=1 ;;
            --change-power-password) CHANGE_POWER_PASSWORD=1 ;;
            *) die "unknown option: $option (use --dry-run and/or --change-power-password)" ;;
        esac
    done

    check_machine
    ensure_venv_support
    ensure_service_user
    install_app
    ensure_config
    # The Power limit pieces go in before the service (re)starts, so it finds them.
    install_power_limit_helper
    install_sudo_rule
    ensure_power_password
    install_service
    report
}

# Run only when executed, not when sourced (the tests source it to call one function).
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi
