#!/usr/bin/env python3
import argparse
import configparser
import json
import re
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import caldav_calendar
import icloud_calendar
from calendar_utils import (
    MAX_CALENDAR_RANGE_DAYS,
    validate_calendar_range,
)
from mock_data import build_mock_events


ROOT = Path(__file__).resolve().parent
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
CALENDAR_PROVIDERS = {
    "caldav": caldav_calendar,
    "icloud": icloud_calendar,
}


class CalendarConfigError(Exception):
    pass


@dataclass(frozen=True)
class CalendarConfig:
    name: str
    calendar_type: str
    url: str
    username: str
    password: str


def load_calendar_configuration():
    try:
        config_text = (ROOT / "calendar.ini").read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise CalendarConfigError(
            "Calendar configuration file calendar.ini is missing."
        ) from error
    except UnicodeError as error:
        raise CalendarConfigError(f"Could not read calendar.ini: {error}") from error
    except OSError as error:
        raise CalendarConfigError(f"Could not read calendar.ini: {error}") from error

    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read_string(config_text)
    except configparser.Error as error:
        raise CalendarConfigError(
            f"Could not parse calendar.ini: {error}"
        ) from error
    refresh_rate = config.get("settings", "refresh-rate", fallback="0").strip()
    if not re.fullmatch(r"\d+", refresh_rate):
        raise CalendarConfigError(
            "[settings] refresh-rate must be a non-negative integer number of minutes."
        )
    refresh_minutes = int(refresh_rate)

    calendar_sections = []
    for section_name in config.sections():
        if section_name.lower() == "calendar":
            calendar_sections.append((section_name, "calendar"))
        elif section_name.lower().startswith("calendar."):
            name = section_name[len("calendar."):]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                raise CalendarConfigError(
                    f"Invalid calendar section '[{section_name}]'. "
                    "Use [calendar.NAME] with a simple name."
                )
            calendar_sections.append((section_name, name))
    if not calendar_sections:
        raise CalendarConfigError(
            "calendar.ini must contain a [calendar] or [calendar.NAME] section."
        )

    calendars = []
    seen_names = set()
    for section_name, name in calendar_sections:
        if name.casefold() in seen_names:
            raise CalendarConfigError(
                f"Calendar name '{name}' is configured more than once."
            )
        seen_names.add(name.casefold())

        section = config[section_name]
        calendar_type = section.get("type", "").strip().lower()
        provider = CALENDAR_PROVIDERS.get(calendar_type)
        if provider is None:
            supported_types = ", ".join(sorted(CALENDAR_PROVIDERS))
            raise CalendarConfigError(
                f"Unsupported calendar type '{calendar_type}' in "
                f"[{section_name}]. Supported types: {supported_types}."
            )

        url = section.get("url", "").strip()
        if not url:
            raise CalendarConfigError(
                f"[{section_name}] must include a calendar URL."
            )
        username = section.get("username", "").strip()
        password = section.get("password", "").strip()
        try:
            url = provider.validate_config(section_name, url, username, password)
        except ValueError as error:
            raise CalendarConfigError(str(error)) from error
        calendars.append(
            CalendarConfig(name, calendar_type, url, username, password)
        )
    return calendars, refresh_minutes


def load_calendar_configs():
    return load_calendar_configuration()[0]


class KioskHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/events":
            self._get_events()
            return
        if path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            body = (ROOT / filename).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def _get_events(self):
        params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        range_start = params.get("start", [""])[0]
        range_end = params.get("end", [""])[0]
        try:
            validate_calendar_range(range_start, range_end)
        except ValueError as error:
            self._send_json({"error": str(error)}, 400)
            return

        if getattr(self.server, "mock_mode", False):
            self._send_json(
                {"events": build_mock_events(), "refresh_minutes": 0}, 200
            )
            return

        calendar_name = "unknown"
        refresh_minutes = 0
        try:
            calendars, refresh_minutes = load_calendar_configuration()
            events = []
            for calendar in calendars:
                calendar_name = calendar.name
                provider = CALENDAR_PROVIDERS[calendar.calendar_type]
                events.extend(
                    provider.fetch_events(
                        calendar.url,
                        calendar.username,
                        calendar.password,
                        range_start,
                        range_end,
                    )
                )
        except CalendarConfigError as error:
            self._send_json({"error": str(error)}, 503)
            return
        except ValueError as error:
            self._send_json(
                {
                    "error": f"Could not load calendar '{calendar_name}': {error}",
                    "refresh_minutes": refresh_minutes,
                },
                502,
            )
            return
        except (URLError, TimeoutError, OSError) as error:
            self._send_json(
                {
                    "error": f"Could not load calendar '{calendar_name}': {error}",
                    "refresh_minutes": refresh_minutes,
                },
                502,
            )
            return
        events.sort(key=lambda event: event["start"])
        self._send_json(
            {"events": events, "refresh_minutes": refresh_minutes}, 200
        )

    def _send_json(self, data, status):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format_string, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description="Serve the homeKiosk calendar.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--mock",
        action="store_true",
        help="serve generated sample events without loading calendar configuration",
    )
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), KioskHandler)
    server.mock_mode = args.mock
    mode = " (mock data; calendar configuration is not used)" if args.mock else ""
    print(f"homeKiosk available at http://{args.host}:{args.port}{mode}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
