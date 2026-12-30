#!/usr/bin/env bash
set -Eeuo pipefail

trap 'status=$?; printf "[homeKiosk setup] ERROR: command failed at line %s (exit %s): %s\n" "$LINENO" "$status" "$BASH_COMMAND" >&2; exit "$status"' ERR

readonly PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
readonly SERVICE_NAME="homekiosk-server.service"
readonly SERVER_UNIT_PATH="/etc/systemd/system/$SERVICE_NAME"
readonly UPDATER_SERVICE_NAME="homekiosk-updater.service"
readonly UPDATER_UNIT_PATH="/etc/systemd/system/$UPDATER_SERVICE_NAME"
readonly GETTY_OVERRIDE="/etc/systemd/system/getty@tty1.service.d/override.conf"
readonly SERVER_UNIT_MARKER="# Managed by homeKiosk setup-debian-kiosk.sh"
readonly UPDATER_UNIT_MARKER="# Managed by homeKiosk setup-debian-kiosk.sh"
readonly GETTY_OVERRIDE_MARKER="# Managed by homeKiosk setup-debian-kiosk.sh"
readonly CURSOR_THEME_NAME="homekiosk-invisible-cursor"
readonly CURSOR_THEME_DIR="/usr/share/icons/$CURSOR_THEME_NAME"
readonly CURSOR_THEME_MARKER="Managed by homeKiosk setup-debian-kiosk.sh"

info() {
    printf '[homeKiosk setup] %s\n' "$*"
}

fail() {
    printf '[homeKiosk setup] ERROR: %s\n' "$*" >&2
    exit 1
}

usage() {
    cat <<'EOF'
Usage: sudo bash ./scripts/setup-debian-kiosk.sh [account]

Installs homeKiosk for a headless Debian kiosk. The account must already have
calendar.ini in this project directory. If account is omitted, the invoking
sudo user is used.
EOF
}

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
    usage
    exit 0
fi

[[ "$EUID" -eq 0 ]] || fail "Root access is required. Run with: sudo bash $0 [account]"
[[ -f /etc/debian_version ]] || fail "This installer supports Debian only (/etc/debian_version was not found)."
command -v systemctl >/dev/null 2>&1 || fail "systemctl is required to configure startup services."
command -v runuser >/dev/null 2>&1 || fail "runuser is required to validate calendar files as the kiosk account."

target_user="${1:-${SUDO_USER:-}}"
[[ -n "$target_user" ]] || fail "Could not determine the kiosk account. Specify it: sudo bash $0 <account>"
[[ "$target_user" =~ ^[a-z_][a-z0-9_-]*[$]?$ ]] || fail "Account name '$target_user' contains unsupported characters."

passwd_entry="$(getent passwd "$target_user")" || fail "Account '$target_user' does not exist."
IFS=: read -r _ _ _ target_gid _ target_home target_shell <<<"$passwd_entry"
[[ -d "$target_home" ]] || fail "Home directory '$target_home' for '$target_user' does not exist."
[[ "$target_shell" == */bash ]] || fail "Account '$target_user' must use Bash for tty1 kiosk autostart (current shell: $target_shell)."
[[ -f "$PROJECT_DIR/server.py" ]] || fail "server.py was not found beside this installer at '$PROJECT_DIR'."
[[ -f "$PROJECT_DIR/calendar.ini" ]] || fail "Real calendar data is not configured: '$PROJECT_DIR/calendar.ini' is missing. Add your iCloud calendar configuration and rerun."

if [[ "$PROJECT_DIR" == *$'\n'* || "$PROJECT_DIR" == *'"'* ]]; then
    fail "Project path contains characters unsupported by this systemd setup: '$PROJECT_DIR'."
fi
if [[ -e "$SERVER_UNIT_PATH" ]] && ! grep -Fq "$SERVER_UNIT_MARKER" "$SERVER_UNIT_PATH"; then
    fail "Refusing to overwrite the existing unmanaged service '$SERVER_UNIT_PATH'."
fi
if [[ -e "$UPDATER_UNIT_PATH" ]] && ! grep -Fq "$UPDATER_UNIT_MARKER" "$UPDATER_UNIT_PATH"; then
    fail "Refusing to overwrite the existing unmanaged service '$UPDATER_UNIT_PATH'."
fi
if [[ -e "$GETTY_OVERRIDE" ]] && ! grep -Fq "$GETTY_OVERRIDE_MARKER" "$GETTY_OVERRIDE"; then
    fail "Refusing to overwrite the existing unmanaged getty override '$GETTY_OVERRIDE'."
fi
if [[ -e "$CURSOR_THEME_DIR" ]] && ! grep -Fq "$CURSOR_THEME_MARKER" "$CURSOR_THEME_DIR/index.theme" 2>/dev/null; then
    fail "Refusing to overwrite the existing unmanaged cursor theme '$CURSOR_THEME_DIR'."
fi

info "Installing Python, Cage, Chromium, emoji fonts, and cursor-theme tools."
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 cage chromium fonts-noto-color-emoji x11-apps

info "Installing a transparent cursor theme for the kiosk."
cursor_theme_tmp="$(mktemp -d)"
trap 'if [[ -n "${cursor_theme_tmp:-}" ]]; then rm -rf -- "$cursor_theme_tmp"; fi' EXIT
mkdir -p "$cursor_theme_tmp/cursors"
python3 - "$cursor_theme_tmp/transparent.png" <<'PY'
import struct
import sys
import zlib


def chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


width = height = 24
pixels = b"".join(b"\0" + bytes(width * 4) for _ in range(height))
png = (
    b"\x89PNG\r\n\x1a\n"
    + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(pixels))
    + chunk(b"IEND", b"")
)
with open(sys.argv[1], "wb") as image:
    image.write(png)
PY
printf '24 0 0 %s/transparent.png\n' "$cursor_theme_tmp" >"$cursor_theme_tmp/cursor.cfg"
xcursorgen "$cursor_theme_tmp/cursor.cfg" "$cursor_theme_tmp/cursors/left_ptr"
xcursorgen "$cursor_theme_tmp/cursor.cfg" "$cursor_theme_tmp/cursors/default"
printf '[Icon Theme]\nName=%s\nComment=%s\n' \
    "$CURSOR_THEME_NAME" "$CURSOR_THEME_MARKER" >"$cursor_theme_tmp/index.theme"
install -d -o root -g root -m 0755 "$CURSOR_THEME_DIR/cursors"
install -o root -g root -m 0644 "$cursor_theme_tmp/index.theme" "$CURSOR_THEME_DIR/index.theme"
install -o root -g root -m 0644 "$cursor_theme_tmp/cursors/left_ptr" "$CURSOR_THEME_DIR/cursors/left_ptr"
install -o root -g root -m 0644 "$cursor_theme_tmp/cursors/default" "$CURSOR_THEME_DIR/cursors/default"
rm -rf -- "$cursor_theme_tmp"
cursor_theme_tmp=""

info "Checking the real calendar configuration without displaying credentials."
if ! (
    cd "$PROJECT_DIR"
    runuser -u "$target_user" -- python3 - <<'PY'
import sys

from server import load_calendar_configs
from scripts.update_kiosk import read_update_interval

try:
    load_calendar_configs()
    read_update_interval()
except Exception as error:
    print(f"Invalid real-calendar configuration: {error}", file=sys.stderr)
    sys.exit(1)
PY
); then
    fail "Fix the calendar and update settings in '$PROJECT_DIR/calendar.ini' before setting up the kiosk."
fi

unit_quote() {
    local value="$1"
    value="${value//\\/\\\\}"
    value="${value//\"/\\\"}"
    value="${value//%/%%}"
    printf '"%s"' "$value"
}

unit_path() {
    local value="$1"
    value="${value//\\/\\\\}"
    value="${value// /\\x20}"
    value="${value//%/%%}"
    printf '%s' "$value"
}

server_unit_tmp="$(mktemp /etc/systemd/system/homekiosk-server.service.XXXXXX)"
cat >"$server_unit_tmp" <<EOF
$SERVER_UNIT_MARKER
[Unit]
Description=homeKiosk calendar server
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$target_user
WorkingDirectory=$(unit_path "$PROJECT_DIR")
ExecStart=/usr/bin/python3 $(unit_quote "$PROJECT_DIR/server.py") --host 127.0.0.1 --port 8000
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
install -o root -g root -m 0644 "$server_unit_tmp" "$SERVER_UNIT_PATH"
rm -f -- "$server_unit_tmp"

updater_unit_tmp="$(mktemp /etc/systemd/system/homekiosk-updater.service.XXXXXX)"
cat >"$updater_unit_tmp" <<EOF
$UPDATER_UNIT_MARKER
[Unit]
Description=homeKiosk automatic updater
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 $(unit_quote "$PROJECT_DIR/scripts/update_kiosk.py") --account $(unit_quote "$target_user")
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
EOF
install -o root -g root -m 0644 "$updater_unit_tmp" "$UPDATER_UNIT_PATH"
rm -f -- "$updater_unit_tmp"

profile_file="$target_home/.bash_profile"
profile_begin="# BEGIN homeKiosk kiosk startup (managed by setup-debian-kiosk.sh)"
profile_end="# END homeKiosk kiosk startup"
if ! grep -Fq "$profile_begin" "$profile_file" 2>/dev/null; then
    touch "$profile_file"
    chown "$target_user:$target_gid" "$profile_file"
    chmod 0644 "$profile_file"
    printf -v launcher_quoted '%q' "$PROJECT_DIR/scripts/start-kiosk.sh"
    cat >>"$profile_file" <<EOF

$profile_begin
if [ -n "\${PS1:-}" ] && [ "\$(tty 2>/dev/null || true)" = "/dev/tty1" ]; then
    exec /bin/bash $launcher_quoted
fi
$profile_end
EOF
    chown "$target_user:$target_gid" "$profile_file"
    info "Added tty1 kiosk startup to '$profile_file'."
else
    info "Kiosk startup is already present in '$profile_file'; leaving it unchanged."
fi

mkdir -p "$(dirname -- "$GETTY_OVERRIDE")"
cat >"$GETTY_OVERRIDE" <<EOF
$GETTY_OVERRIDE_MARKER
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin $target_user --noclear %I \${TERM}
EOF

systemctl daemon-reload
systemctl enable "$SERVICE_NAME"
systemctl restart "$SERVICE_NAME"
systemctl enable "$UPDATER_SERVICE_NAME"
if [[ "${HOMEKIOSK_UPDATE_IN_PROGRESS:-}" != "1" ]]; then
    systemctl restart "$UPDATER_SERVICE_NAME"
fi
systemctl enable getty@tty1.service

info "Setup complete. The server is enabled now; the kiosk will start on tty1 after the next reboot."
info "Automatic updates are controlled by [settings] update-interval-minutes in calendar.ini; 0 disables them."
info "Check server errors with: sudo journalctl -u $SERVICE_NAME"
info "Ensure a display is connected; Cage requires a local seat/DRM device even without a desktop environment."
