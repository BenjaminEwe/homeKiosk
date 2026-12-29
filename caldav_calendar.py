import base64
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from calendar_utils import validate_calendar_range
from icloud_calendar import (
    FETCH_TIMEOUT,
    _read_bounded_response,
    parse_calendar,
)


class CalDAVRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if code not in (307, 308) or _origin(new_url) != _origin(request.full_url):
            return None
        return super().redirect_request(
            request, response, code, message, headers, new_url
        )


def _origin(url):
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    hostname = (parts.hostname or "").lower()
    port = parts.port or (443 if scheme == "https" else 80)
    return scheme, hostname, port


def validate_url(url):
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
        parts.port
    except ValueError as error:
        raise ValueError("Use a valid HTTP or HTTPS CalDAV URL.") from error
    if (
        parts.scheme.lower() not in ("http", "https")
        or not hostname
        or parts.username is not None
        or parts.password is not None
        or parts.fragment
    ):
        raise ValueError(
            "Use a valid HTTP or HTTPS CalDAV URL without embedded credentials."
        )
    return url


def validate_config(section_name, url, username, password):
    try:
        url = validate_url(url)
    except ValueError as error:
        raise ValueError(
            f"[{section_name}] must include a valid HTTP or HTTPS CalDAV URL."
        ) from error
    if (
        not username
        or ":" in username
        or any(ord(char) < 32 or ord(char) == 127 for char in username)
        or not password
    ):
        raise ValueError(
            f"[{section_name}] CalDAV calendars require username and password."
        )
    return url


def fetch_events(url, username, password, start, end):
    url = validate_url(url)
    query_start, query_end = validate_calendar_range(start, end)
    credentials = base64.b64encode(
        f"{username}:{password}".encode("utf-8")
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
    try:
        with build_opener(CalDAVRedirectHandler()).open(
            request, timeout=FETCH_TIMEOUT
        ) as response:
            content = _read_bounded_response(response, "CalDAV response")
    except HTTPError as error:
        if error.code == 401:
            raise ValueError(
                "CalDAV authentication failed. Check the username and password "
                "in calendar.ini."
            ) from error
        if error.code == 403:
            raise ValueError(
                "CalDAV denied access (HTTP 403). Check the calendar URL and "
                "account permissions."
            ) from error
        raise

    try:
        document = ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        raise ValueError("The CalDAV server returned an invalid response.") from error

    calendar_data_tag = "{urn:ietf:params:xml:ns:caldav}calendar-data"
    events = []
    for element in document.iter(calendar_data_tag):
        if element.text:
            events.extend(parse_calendar(element.text.encode("utf-8")))
    return sorted(events, key=lambda event: event["start"])
