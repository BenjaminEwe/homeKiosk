#!/usr/bin/env python3
import argparse
import configparser
import os
import subprocess
import sys
import time
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent.parent
SETUP_SCRIPT = PROJECT_DIR / "scripts" / "setup-debian-kiosk.sh"
PENDING_SETUP_MARKER = PROJECT_DIR / ".homekiosk-update-pending"
POLL_WHEN_DISABLED_SECONDS = 60


def read_update_interval():
    config = configparser.ConfigParser(interpolation=None)
    config_path = PROJECT_DIR / "calendar.ini"
    try:
        with config_path.open(encoding="utf-8") as config_file:
            config.read_file(config_file)
    except (OSError, UnicodeError, configparser.Error) as error:
        raise ValueError(
            f"Could not read update settings from calendar.ini: {error}"
        ) from error

    value = config.get("settings", "update-interval-minutes", fallback="0").strip()
    if not value.isdecimal():
        raise ValueError(
            "[settings] update-interval-minutes must be a non-negative integer."
        )
    return int(value)


def run_as_account(account, *command, capture_output=False):
    return subprocess.run(
        ["runuser", "-u", account, "--", *command],
        check=True,
        text=True,
        capture_output=capture_output,
    )


def git_as_account(account, *arguments, capture_output=False):
    return run_as_account(
        account,
        "git",
        "-C",
        str(PROJECT_DIR),
        *arguments,
        capture_output=capture_output,
    )


def complete_setup(account):
    PENDING_SETUP_MARKER.write_text("pending\n", encoding="utf-8")
    environment = os.environ.copy()
    environment["HOMEKIOSK_UPDATE_IN_PROGRESS"] = "1"
    subprocess.run(
        ["bash", str(SETUP_SCRIPT), account],
        check=True,
        env=environment,
    )
    subprocess.run(
        ["systemctl", "restart", "getty@tty1.service"],
        check=True,
    )
    PENDING_SETUP_MARKER.unlink(missing_ok=True)
    print("[homeKiosk updater] Setup and kiosk restart completed.", flush=True)


def update_once(account):
    print("[homeKiosk updater] Fetching origin/main.", flush=True)
    git_as_account(account, "fetch", "origin", "main")
    current = git_as_account(
        account, "rev-parse", "HEAD", capture_output=True
    ).stdout.strip()
    remote = git_as_account(
        account, "rev-parse", "origin/main", capture_output=True
    ).stdout.strip()
    if current == remote:
        if PENDING_SETUP_MARKER.exists():
            print(
                "[homeKiosk updater] Retrying incomplete setup and restart.",
                flush=True,
            )
            complete_setup(account)
            return True
        print("[homeKiosk updater] Already up to date.", flush=True)
        return False

    print(
        "[homeKiosk updater] New commits found; discarding local changes.",
        flush=True,
    )
    git_as_account(account, "check-ignore", "-q", "--", "calendar.ini")
    git_as_account(
        account,
        "clean",
        "-fd",
        "-e",
        "/calendar.ini",
        "-e",
        "/.homekiosk-update-pending",
    )
    git_as_account(account, "reset", "--hard", "origin/main")
    updated = git_as_account(
        account, "rev-parse", "HEAD", capture_output=True
    ).stdout.strip()
    if updated != remote:
        raise RuntimeError("The reset commit does not match origin/main.")
    complete_setup(account)
    return True


def main():
    parser = argparse.ArgumentParser(description="Periodically update homeKiosk.")
    parser.add_argument("--account", required=True)
    account = parser.parse_args().account

    while True:
        try:
            interval = read_update_interval()
            if interval == 0:
                time.sleep(POLL_WHEN_DISABLED_SECONDS)
                continue
            time.sleep(interval * 60)
            if update_once(account):
                os.execv(
                    sys.executable,
                    [
                        sys.executable,
                        str(Path(__file__).resolve()),
                        "--account",
                        account,
                    ],
                )
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
            print(f"[homeKiosk updater] ERROR: {error}", file=sys.stderr, flush=True)
            time.sleep(POLL_WHEN_DISABLED_SECONDS)


if __name__ == "__main__":
    main()
