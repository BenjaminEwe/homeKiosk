#!/usr/bin/env python3
import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


ROOT = Path(__file__).resolve().parent
MAX_FEED_BYTES = 2 * 1024 * 1024
FETCH_TIMEOUT = 10
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


def validate_feed_url(url):
    parts = urlsplit(url)
    hostname = (parts.hostname or "").lower()
    if (
        parts.scheme not in ("https", "webcal")
        or not re.fullmatch(r"(?:p\d+-)?caldav\.icloud\.com", hostname)
        or parts.username is not None
        or parts.password is not None
        or parts.port not in (None, 443)
    ):
        raise ValueError("Use an HTTPS Apple iCloud calendar subscription link.")
    return urlunsplit(parts._replace(scheme="https"))


class ICloudRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        new_url = validate_feed_url(new_url)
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
        content = response.read(MAX_FEED_BYTES + 1)
    if len(content) > MAX_FEED_BYTES:
        raise ValueError("The calendar feed is too large.")
    return parse_calendar(content)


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
        params = parse_qs(urlsplit(self.path).query)
        url = params.get("url", [""])[0]
        try:
            events = fetch_calendar(url)
        except ValueError as error:
            self._send_json({"error": str(error)}, 400)
            return
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            self._send_json({"error": f"Could not load calendar: {error}"}, 502)
            return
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
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), KioskHandler)
    print(f"homeKiosk available at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
