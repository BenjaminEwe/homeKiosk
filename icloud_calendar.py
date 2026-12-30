import base64
import re
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from calendar_utils import validate_calendar_range

MAX_FEED_BYTES = 2 * 1024 * 1024
FETCH_TIMEOUT = 10


class ICloudCalendarError(ValueError):
    pass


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


def validate_feed_url(url):
    url = validate_icloud_url(url)
    if not is_public_feed_path(urlsplit(url).path):
        raise ValueError(
            "Use the public Apple iCloud calendar subscription link."
        )
    return url


def validate_config(section_name, url, username, password):
    try:
        url = validate_icloud_url(url)
    except ValueError as error:
        raise ValueError(
            f"[{section_name}] must include a supported Apple iCloud calendar URL."
        ) from error

    if not is_public_feed_path(urlsplit(url).path) and (
        not username
        or ":" in username
        or any(ord(char) < 32 or ord(char) == 127 for char in username)
        or not password
    ):
        raise ValueError(
            f"Private calendars in [{section_name}] require username and password."
        )
    return url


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


def fetch_calendar(url, start=None, end=None):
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
    events = parse_calendar(content)
    if start is None or end is None:
        return events
    validate_calendar_range(start, end)
    return [
        event
        for event in events
        if event["start"][:10] < end
        and event["end"][:10] > start
    ]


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


def fetch_events(url, username, password, start, end):
    try:
        if is_public_feed_path(urlsplit(url).path):
            return fetch_calendar(url, start, end)
        return fetch_caldav_calendar(url, username, password, start, end)
    except HTTPError as error:
        if error.code == 401:
            raise ICloudCalendarError(
                "iCloud authentication failed. Check the username and "
                "app-specific password in calendar.ini."
            ) from error
        if error.code == 403:
            raise ICloudCalendarError(
                "iCloud denied access (HTTP 403). Verify that the CalDAV URL "
                "is current and that the Apple Account has permission to access it."
            ) from error
        raise
