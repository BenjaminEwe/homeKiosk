import re
from urllib.parse import quote
from urllib.request import Request, urlopen

from calendar_utils import validate_calendar_range
from icloud_calendar import (
    FETCH_TIMEOUT,
    _read_bounded_response,
    parse_calendar,
)


GOOGLE_CALENDAR_URL = "https://calendar.google.com/calendar/ical"


def calendar_url(locale, language="en"):
    locale = locale.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]*", locale):
        raise ValueError(
            "must include a holiday locale such as 'danish' from the "
            "Google holiday calendar list."
        )
    language = language.strip().lower()
    if not re.fullmatch(r"[a-z]{2,3}", language):
        raise ValueError(
            "language must be a two- or three-letter Google Calendar language "
            "code, such as 'da'."
        )
    calendar_id = (
        f"{language}.{locale}.official#holiday@group.v.calendar.google.com"
    )
    return f"{GOOGLE_CALENDAR_URL}/{quote(calendar_id, safe='')}/public/basic.ics"


def fetch_events(url, username, password, start, end):
    validate_calendar_range(start, end)
    request = Request(
        url,
        headers={
            "Accept": "text/calendar, text/plain;q=0.9",
            "User-Agent": "homeKiosk/1.0",
        },
    )
    with urlopen(request, timeout=FETCH_TIMEOUT) as response:
        content = _read_bounded_response(response, "Holiday calendar response")

    range_start, range_end = start, end
    return [
        event
        for event in parse_calendar(content)
        if range_start <= event["start"][:10] < range_end
    ]
