#!/usr/bin/env python3
import argparse
import base64
import configparser
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.etree import ElementTree
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mock_data import build_mock_events


ROOT = Path(__file__).resolve().parent
MAX_FEED_BYTES = 2 * 1024 * 1024
MAX_CALENDAR_RANGE_DAYS = 62
FETCH_TIMEOUT = 10
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


def validate_feed_url(url):
    url = validate_icloud_url(url)
    parts = urlsplit(url)
    if not is_public_feed_path(parts.path):
        raise ValueError(
            "Use the public Apple iCloud calendar subscription link."
        )
    return url


def validate_icloud_url(url):
    parts = urlsplit(url)
    hostname = (parts.hostname or "").lower()
    if (
        parts.scheme not in ("https", "webcal")
        or not re.fullmatch(r"(?:p\d+-)?caldav\.icloud\.com", hostname)
        or parts.username is not None
        or parts.password is not None
        or parts.port not in (None, 443)
    ):
        raise ValueError("Use an Apple iCloud CalDAV URL over HTTPS.")
    return urlunsplit(parts._replace(scheme="https"))


def is_public_feed_path(path):
    prefix = "/published/2/"
    return path.startswith(prefix) and len(path) > len(prefix)


def validate_calendar_range(start, end):
    if (
        not isinstance(start, str)
        or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start)
        or not isinstance(end, str)
        or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", end)
    ):
        raise ValueError("Calendar range must use YYYY-MM-DD dates.")
    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end)
    except ValueError as error:
        raise ValueError("Calendar range contains an invalid date.") from error
    range_days = (end_date - start_date).days
    if range_days <= 0 or range_days > MAX_CALENDAR_RANGE_DAYS:
        raise ValueError(
            f"Calendar range must be between 1 and {MAX_CALENDAR_RANGE_DAYS} days."
        )
    return (
        start_date.strftime("%Y%m%dT000000Z"),
        end_date.strftime("%Y%m%dT000000Z"),
    )


class CalendarConfigError(Exception):
    pass


@dataclass(frozen=True)
class CalendarConfig:
    name: str
    calendar_type: str
    url: str
    username: str
    password: str


def load_calendar_configs():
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
        if calendar_type != "icloud":
            raise CalendarConfigError(
                f"Unsupported calendar type '{calendar_type}' in "
                f"[{section_name}]. Supported types: icloud."
            )

        url = section.get("url", "").strip()
        if not url:
            raise CalendarConfigError(
                f"[{section_name}] must include a calendar URL."
            )
        try:
            url = validate_icloud_url(url)
        except ValueError as error:
            raise CalendarConfigError(
                f"[{section_name}] must include a supported Apple iCloud calendar URL."
            ) from error

        username = section.get("username", "").strip()
        password = section.get("password", "").strip()
        if not is_public_feed_path(urlsplit(url).path) and (
            not username
            or ":" in username
            or any(ord(char) < 32 or ord(char) == 127 for char in username)
            or not password
        ):
            raise CalendarConfigError(
                f"Private calendars in [{section_name}] require username and password."
            )
        calendars.append(
            CalendarConfig(name, calendar_type, url, username, password)
        )
    return calendars


class ICloudRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        new_url = validate_feed_url(new_url)
        return super().redirect_request(
            request, response, code, message, headers, new_url
        )


class ICloudCalDAVRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        new_url = validate_icloud_url(new_url)
        if (
            code not in (307, 308)
            or urlsplit(new_url).hostname != urlsplit(request.full_url).hostname
        ):
            return None
        return super().redirect_request(
            request, response, code, message, headers, new_url
        )


def _unfold_lines(content):
    lines = []
    for line in content.decode("utf-8-sig", errors="replace").splitlines():
        if line.startswith((" ", "\t")) and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


def _parse_ical_datetime(value, params):
    if params.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d").date().isoformat(), True

    utc = value.endswith("Z")
    raw = value[:-1] if utc else value
    parsed = None
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M"):
        try:
            parsed = datetime.strptime(raw, fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        raise ValueError("Invalid calendar date")
    if utc:
        parsed = parsed.replace(tzinfo=timezone.utc)
    elif params.get("TZID"):
        try:
            parsed = parsed.replace(tzinfo=ZoneInfo(params["TZID"]))
        except ZoneInfoNotFoundError:
            pass
    return parsed.isoformat(), False


def _unescape_ical_text(value):
    return re.sub(
        r"\\([\\,;Nn])",
        lambda match: "\n" if match.group(1).lower() == "n" else match.group(1),
        value,
    )


def parse_calendar(content):
    events = []
    current = None
    for line in _unfold_lines(content):
        if line.upper() == "BEGIN:VEVENT":
            current = {}
            continue
        if line.upper() == "END:VEVENT":
            if current and "DTSTART" in current:
                try:
                    start, all_day = _parse_ical_datetime(*current["DTSTART"])
                    if "DTEND" in current:
                        end, _ = _parse_ical_datetime(*current["DTEND"])
                    elif all_day:
                        end = (
                            datetime.fromisoformat(start) + timedelta(days=1)
                        ).date().isoformat()
                    else:
                        end = start
                except ValueError:
                    current = None
                    continue
                events.append(
                    {
                        "summary": _unescape_ical_text(
                            current.get("SUMMARY", ("Event", {}))[0]
                        ),
                        "start": start,
                        "end": end,
                        "all_day": all_day,
                    }
                )
            current = None
            continue
        if current is None or ":" not in line:
            continue
        name_and_params, value = line.split(":", 1)
        parts = name_and_params.split(";")
        name = parts[0].upper()
        params = {}
        for item in parts[1:]:
            if "=" in item:
                key, param_value = item.split("=", 1)
                params[key.upper()] = param_value.strip('"')
        if name in ("DTSTART", "DTEND", "SUMMARY"):
            current[name] = (value, params)
    return sorted(events, key=lambda event: event["start"])


def fetch_calendar(url):
    url = validate_feed_url(url)
    request = Request(
        url,
        headers={
            "Accept": "text/calendar, text/plain;q=0.9",
            "User-Agent": "homeKiosk/1.0",
        },
    )
    with build_opener(ICloudRedirectHandler()).open(
        request, timeout=FETCH_TIMEOUT
    ) as response:
        content = _read_bounded_response(response, "Calendar feed")
    return parse_calendar(content)


def _read_bounded_response(response, description):
    headers = getattr(response, "headers", None)
    content_length = headers.get("Content-Length") if headers else None
    reported_size = None
    if content_length is not None and str(content_length).isdecimal():
        reported_size = int(content_length)
        if reported_size > MAX_FEED_BYTES:
            excess = reported_size - MAX_FEED_BYTES
            byte_unit = "byte" if excess == 1 else "bytes"
            raise ValueError(
                f"{description} is {reported_size:,} bytes, "
                f"{excess:,} {byte_unit} above the 2 MiB limit."
            )

    content = response.read(MAX_FEED_BYTES + 1)
    if len(content) > MAX_FEED_BYTES:
        size_note = (
            "the total size was not provided."
            if reported_size is None
            else "the reported Content-Length was inaccurate."
        )
        raise ValueError(
            f"{description} exceeds the 2 MiB limit by at least 1 byte; "
            f"{size_note}"
        )
    return content


def fetch_caldav_calendar(url, username, app_specific_password, start, end):
    url = validate_icloud_url(url)
    query_start, query_end = validate_calendar_range(start, end)
    credentials = base64.b64encode(
        f"{username}:{app_specific_password}".encode("utf-8")
    ).decode("ascii")
    body = f"""<?xml version="1.0" encoding="utf-8"?>
<C:calendar-query xmlns:C="urn:ietf:params:xml:ns:caldav" xmlns:D="DAV:">
  <D:prop><C:calendar-data /></D:prop>
  <C:filter>
    <C:comp-filter name="VCALENDAR">
      <C:comp-filter name="VEVENT">
        <C:time-range start="{query_start}" end="{query_end}" />
      </C:comp-filter>
    </C:comp-filter>
  </C:filter>
</C:calendar-query>
""".encode("ascii")
    request = Request(
        url,
        data=body,
        method="REPORT",
        headers={
            "Accept": "application/xml",
            "Authorization": f"Basic {credentials}",
            "Content-Type": "application/xml; charset=utf-8",
            "Depth": "1",
            "User-Agent": "homeKiosk/1.0",
        },
    )
    with build_opener(ICloudCalDAVRedirectHandler()).open(
        request, timeout=FETCH_TIMEOUT
    ) as response:
        content = _read_bounded_response(response, "CalDAV response")
    try:
        document = ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        raise ValueError("iCloud returned an invalid CalDAV response.") from error

    calendar_data_tag = "{urn:ietf:params:xml:ns:caldav}calendar-data"
    events = []
    for element in document.iter(calendar_data_tag):
        if element.text:
            events.extend(parse_calendar(element.text.encode("utf-8")))
    return sorted(events, key=lambda event: event["start"])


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
            self._send_json({"events": build_mock_events()}, 200)
            return

        calendar_name = "unknown"
        try:
            calendars = load_calendar_configs()
            events = []
            for calendar in calendars:
                calendar_name = calendar.name
                if (
                    calendar.calendar_type == "icloud"
                    and is_public_feed_path(urlsplit(calendar.url).path)
                ):
                    events.extend(fetch_calendar(calendar.url))
                else:
                    events.extend(
                        fetch_caldav_calendar(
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
        except HTTPError as error:
            if error.code == 401:
                message = (
                    f"iCloud authentication failed for calendar '{calendar_name}'. "
                    "Check its username and app-specific password in calendar.ini."
                )
            elif error.code == 403:
                message = (
                    f"iCloud denied access to calendar '{calendar_name}' (HTTP 403). "
                    "Verify that its CalDAV URL is current and that this Apple Account "
                    "has permission to access it."
                )
            else:
                message = f"Could not load calendar '{calendar_name}': {error}"
            self._send_json({"error": message}, 502)
            return
        except ValueError as error:
            self._send_json(
                {"error": f"Could not load calendar '{calendar_name}': {error}"},
                502,
            )
            return
        except (URLError, TimeoutError, OSError) as error:
            self._send_json(
                {"error": f"Could not load calendar '{calendar_name}': {error}"},
                502,
            )
            return
        events.sort(key=lambda event: event["start"])
        self._send_json({"events": events}, 200)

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
