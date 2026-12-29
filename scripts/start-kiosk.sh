#!/usr/bin/env bash
set -Eeuo pipefail

readonly SERVER_URL="http://127.0.0.1:8000"
readonly SERVER_SERVICE="homekiosk-server.service"

fail() {
    printf '[homeKiosk kiosk] ERROR: %s\n' "$*" >&2
    exit 1
}

for command_name in cage chromium python3; do
    command -v "$command_name" >/dev/null 2>&1 \
        || fail "Required command '$command_name' is not installed. Run scripts/setup-debian-kiosk.sh."
done

printf '[homeKiosk kiosk] Waiting for the real-calendar server at %s ...\n' "$SERVER_URL"
if ! python3 - "$SERVER_URL" <<'PY'
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

url = sys.argv[1]
last_error = "no response"
for _ in range(60):
    try:
        with urlopen(url, timeout=1) as response:
            if response.status == 200:
                sys.exit(0)
            last_error = f"HTTP status {response.status}"
    except (OSError, URLError) as error:
        last_error = str(error)
    time.sleep(1)

print(f"Server did not become ready: {last_error}", file=sys.stderr)
sys.exit(1)
PY
then
    fail "The calendar server did not start. Check it with: sudo systemctl status $SERVER_SERVICE and sudo journalctl -u $SERVER_SERVICE."
fi

printf '[homeKiosk kiosk] Starting Chromium fullscreen in Cage.\n'
if XCURSOR_THEME=homekiosk-invisible-cursor \
    cage -- chromium --kiosk --no-first-run --no-default-browser-check \
    --ozone-platform=wayland --disable-gpu "$SERVER_URL"; then
        fail "Cage/Chromium exited unexpectedly."
else
    status=$?
    fail "Cage/Chromium failed with exit status $status."
fi
