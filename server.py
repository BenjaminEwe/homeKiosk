#!/usr/bin/env python3
import argparse
import configparser
import json
import math
import re
from dataclasses import dataclass
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import caldav_calendar
import holiday_calendar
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
    "holiday": holiday_calendar,
    "icloud": icloud_calendar,
}
CALENDAR_COLOR_PATTERN = re.compile(
    r"(?:#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})|[a-z]+)",
    re.IGNORECASE,
)
WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


class CalendarConfigError(Exception):
    pass


@dataclass(frozen=True)
class PersonConfig:
    name: str
    color: str
    emoji: str
    prefixes: tuple
    birthday: Optional[date] = None


@dataclass(frozen=True)
class CalendarConfig:
    name: str
    calendar_type: str
    url: str
    username: str
    password: str
    color: str = ""
    prefix_colors: tuple = ()
    people: tuple = ()
    match_people: bool = False


@dataclass(frozen=True)
class BinDayConfig:
    name: str
    emoji: str
    color: str
    weekday: int
    frequency: str


@dataclass(frozen=True)
class ServerConfig:
    calendars: tuple
    refresh_minutes: int
    strip_person_prefixes: bool
    locale: str
    dark_mode: bool
    show_week_numbers: bool
    kiosk_scale_factor: float = 1.0
    bin_days: tuple = ()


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
    locale = config.get("settings", "locale", fallback="").strip()
    if locale and not re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", locale):
        raise CalendarConfigError(
            "[settings] locale must be a valid BCP 47 language tag."
        )
    try:
        strip_person_prefixes = config.getboolean(
            "settings", "strip-person-prefixes", fallback=True
        )
    except ValueError as error:
        raise CalendarConfigError(
            "[settings] strip-person-prefixes must be a boolean value."
        ) from error
    try:
        dark_mode = config.getboolean("settings", "dark-mode", fallback=False)
    except ValueError as error:
        raise CalendarConfigError(
            "[settings] dark-mode must be a boolean value."
        ) from error
    try:
        show_week_numbers = config.getboolean(
            "settings", "show-week-numbers", fallback=True
        )
    except ValueError as error:
        raise CalendarConfigError(
            "[settings] show-week-numbers must be a boolean value."
        ) from error
    try:
        kiosk_scale_factor = config.getfloat(
            "settings", "kiosk-scale-factor", fallback=1.0
        )
    except ValueError as error:
        raise CalendarConfigError(
            "[settings] kiosk-scale-factor must be a positive number."
        ) from error
    if not math.isfinite(kiosk_scale_factor) or kiosk_scale_factor <= 0:
        raise CalendarConfigError(
            "[settings] kiosk-scale-factor must be a positive number."
        )

    calendar_sections = []
    bin_day_sections = []
    person_sections = []
    seen_bin_day_names = set()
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
        elif section_name.lower().startswith("person."):
            name = section_name[len("person."):]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                raise CalendarConfigError(
                    f"Invalid person section '[{section_name}]'. "
                    "Use [person.NAME] with a simple name."
                )
            person_sections.append((section_name, name))
        elif section_name.lower().startswith("bin_day."):
            name = section_name[len("bin_day."):]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                raise CalendarConfigError(
                    f"Invalid bin-day section '[{section_name}]'. "
                    "Use [bin_day.NAME] with a simple name."
                )
            if name.casefold() in seen_bin_day_names:
                raise CalendarConfigError(
                    f"Bin-day name '{name}' is configured more than once."
                )
            seen_bin_day_names.add(name.casefold())
            bin_day_sections.append((section_name, name))
    if not calendar_sections:
        raise CalendarConfigError(
            "calendar.ini must contain a [calendar] or [calendar.NAME] section."
        )

    bin_days = []
    for section_name, section_id in bin_day_sections:
        section = config[section_name]
        name = section.get(
            "name", section_id.replace("_", " ").replace("-", " ").title()
        ).strip()
        emoji = section.get("emoji", "🗑️").strip()
        color = section.get("color", "#64748b").strip()
        weekday_name = section.get("weekday", "").strip().casefold()
        frequency = section.get("frequency", "weekly").strip().casefold()
        if not name or len(name) > 40:
            raise CalendarConfigError(
                f"[{section_name}] name must contain 1 to 40 characters."
            )
        if not emoji or len(emoji) > 8:
            raise CalendarConfigError(
                f"[{section_name}] emoji must contain 1 to 8 characters."
            )
        if not CALENDAR_COLOR_PATTERN.fullmatch(color):
            raise CalendarConfigError(
                f"[{section_name}] color must be a CSS color name or hex value."
            )
        if weekday_name not in WEEKDAYS:
            raise CalendarConfigError(
                f"[{section_name}] weekday must be a weekday name "
                "(Monday through Sunday)."
            )
        if frequency not in ("weekly", "odds", "evens"):
            raise CalendarConfigError(
                f"[{section_name}] frequency must be weekly, odds, or evens."
            )
        if section.get("week", "").strip():
            raise CalendarConfigError(
                f"[{section_name}] week is no longer supported; set "
                "frequency to weekly, odds, or evens."
            )
        bin_days.append(
            BinDayConfig(
                name,
                emoji,
                color,
                WEEKDAYS[weekday_name],
                frequency,
            )
        )

    people = []
    seen_people = set()
    for section_name, name in person_sections:
        if name.casefold() in seen_people:
            raise CalendarConfigError(
                f"Person '{name}' is configured more than once."
            )
        seen_people.add(name.casefold())

        section = config[section_name]
        person_color = section.get("color", "").strip()
        emoji = section.get("emoji", "").strip()
        prefix_value = section.get("prefixes", "").strip()
        if not person_color or not emoji or not prefix_value:
            raise CalendarConfigError(
                f"[{section_name}] must include color, emoji, and prefixes."
            )
        if not CALENDAR_COLOR_PATTERN.fullmatch(person_color):
            raise CalendarConfigError(
                f"[{section_name}] color must be a CSS color name or hex value."
            )
        prefixes = tuple(prefix.strip() for prefix in prefix_value.split(","))
        if any(not prefix for prefix in prefixes):
            raise CalendarConfigError(
                f"[{section_name}] prefixes must contain comma-separated "
                "event title prefixes."
            )
        birthday_value = section.get("birthday", "").strip()
        birthday = None
        if birthday_value:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", birthday_value):
                raise CalendarConfigError(
                    f"[{section_name}] birthday must use YYYY-MM-DD format."
                )
            try:
                birthday = date.fromisoformat(birthday_value)
            except ValueError as error:
                raise CalendarConfigError(
                    f"[{section_name}] birthday must be a valid date."
                ) from error
        people.append(PersonConfig(name, person_color, emoji, prefixes, birthday))
    people = tuple(people)

    calendars = []
    seen_names = set()
    for section_name, name in calendar_sections:
        if name.casefold() in seen_names:
            raise CalendarConfigError(
                f"Calendar name '{name}' is configured more than once."
            )
        seen_names.add(name.casefold())

        section = config[section_name]
        try:
            match_people = section.getboolean("match-people", fallback=False)
        except ValueError as error:
            raise CalendarConfigError(
                f"[{section_name}] match-people must be a boolean value."
            ) from error
        if any(option.startswith("person-") for option in section):
            raise CalendarConfigError(
                f"[{section_name}] person rules now belong in [person.NAME] "
                "sections; enable matching with match-people = true."
            )
        calendar_type = section.get("type", "").strip().lower()
        provider = CALENDAR_PROVIDERS.get(calendar_type)
        if provider is None:
            supported_types = ", ".join(sorted(CALENDAR_PROVIDERS))
            raise CalendarConfigError(
                f"Unsupported calendar type '{calendar_type}' in "
                f"[{section_name}]. Supported types: {supported_types}."
            )

        username = section.get("username", "").strip()
        password = section.get("password", "").strip()
        if calendar_type == "holiday":
            holiday_locale = section.get("locale", "").strip()
            holiday_language = section.get("language", "en").strip()
            try:
                url = provider.calendar_url(
                    holiday_locale, holiday_language
                )
            except ValueError as error:
                raise CalendarConfigError(
                    f"[{section_name}] {error}"
                ) from error
        else:
            url = section.get("url", "").strip()
            if not url:
                raise CalendarConfigError(
                    f"[{section_name}] must include a calendar URL."
                )
            try:
                url = provider.validate_config(
                    section_name, url, username, password
                )
            except ValueError as error:
                raise CalendarConfigError(str(error)) from error
        color = section.get("color", "").strip()
        if color and not CALENDAR_COLOR_PATTERN.fullmatch(color):
            raise CalendarConfigError(
                f"[{section_name}] color must be a CSS color name or hex value."
            )
        prefix_colors = []
        for option, value in section.items():
            if not option.startswith("color-"):
                continue
            prefix_color = option[len("color-"):].strip()
            if not CALENDAR_COLOR_PATTERN.fullmatch(prefix_color):
                raise CalendarConfigError(
                    f"[{section_name}] '{option}' must use a CSS color name "
                    "or hex value."
                )
            prefixes = [prefix.strip() for prefix in value.split(",")]
            if not prefixes or any(not prefix for prefix in prefixes):
                raise CalendarConfigError(
                    f"[{section_name}] '{option}' must contain comma-separated "
                    "event title prefixes."
                )
            prefix_colors.extend(
                (prefix, prefix_color) for prefix in prefixes
            )
        calendars.append(
            CalendarConfig(
                name,
                calendar_type,
                url,
                username,
                password,
                color,
                tuple(prefix_colors),
                people,
                match_people,
            )
        )
    return ServerConfig(
        calendars=tuple(calendars),
        refresh_minutes=refresh_minutes,
        strip_person_prefixes=strip_person_prefixes,
        locale=locale,
        dark_mode=dark_mode,
        show_week_numbers=show_week_numbers,
        kiosk_scale_factor=kiosk_scale_factor,
        bin_days=tuple(bin_days),
    )


def load_calendar_configs():
    return list(load_calendar_configuration().calendars)


def _match_person_prefix(summary, start, people):
    candidates = sorted(
        (
            (prefix, person)
            for person in people
            for prefix in person.prefixes
        ),
        key=lambda candidate: len(candidate[0]),
        reverse=True,
    )
    for prefix, person in candidates:
        end = start + len(prefix)
        if (
            summary[start:end].casefold() == prefix.casefold()
            and (
                end == len(summary)
                or not (summary[end].isalnum() or summary[end] == "_")
            )
        ):
            return person, end
    return None


def _match_people_at_title_start(summary, people):
    matched_people = []
    cursor = 0
    while True:
        while cursor < len(summary) and summary[cursor].isspace():
            cursor += 1
        match = _match_person_prefix(summary, cursor, people)
        if match is None:
            break
        person, cursor = match
        if person not in matched_people:
            matched_people.append(person)

        connector = re.match(
            r"\s*(?:and\b|[+&,]|og)\s*", summary[cursor:], re.IGNORECASE
        )
        if connector is None:
            break
        next_cursor = cursor + connector.end()
        if _match_person_prefix(summary, next_cursor, people) is None:
            break
        cursor = next_cursor
    return matched_people, cursor


def apply_calendar_colors(events, calendar, strip_person_prefixes=True):
    prefix_colors = sorted(
        calendar.prefix_colors, key=lambda rule: len(rule[0]), reverse=True
    )
    colored_events = []
    for event in events:
        colored_event = dict(event)
        summary = colored_event.get("summary", "")
        matched_people, matched_end = (
            _match_people_at_title_start(summary, calendar.people)
            if calendar.match_people
            else ([], 0)
        )
        if matched_people:
            emojis = [person.emoji for person in matched_people]
            colors = [person.color for person in matched_people]
            if len(colors) == 1:
                colored_event["color"] = colors[0]
            else:
                colored_event["colors"] = colors
            if strip_person_prefixes:
                remainder = summary[matched_end:].lstrip()
                colored_event["summary"] = " ".join(emojis)
                if remainder:
                    remainder = remainder[0].upper() + remainder[1:]
                    colored_event["summary"] += f" {remainder}"
            else:
                colored_event["summary"] = f"{' '.join(emojis)} {summary}"
            colored_events.append(colored_event)
            continue
        for prefix, color in prefix_colors:
            if (
                summary.casefold().startswith(prefix.casefold())
                and (
                    len(summary) == len(prefix)
                    or summary[len(prefix)].isspace()
                )
            ):
                colored_event["color"] = color
                break
        else:
            if calendar.color:
                colored_event["color"] = calendar.color
        colored_events.append(colored_event)
    return colored_events


def build_birthdays(start, end, people):
    range_start = date.fromisoformat(start)
    range_end = date.fromisoformat(end)
    birthdays = []
    for person in people:
        if person.birthday is None:
            continue
        for year in range(range_start.year, range_end.year + 1):
            try:
                birthday = person.birthday.replace(year=year)
            except ValueError:
                continue
            if range_start <= birthday < range_end:
                birthdays.append(
                    {
                        "date": birthday.isoformat(),
                        "name": person.name,
                        "emoji": person.emoji,
                        "age": year - person.birthday.year,
                    }
                )
    return sorted(birthdays, key=lambda birthday: birthday["date"])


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
                {
                    "events": build_mock_events(),
                    "birthdays": [],
                    "refresh_minutes": 0,
                    "locale": "",
                    "show_week_numbers": True,
                    "kiosk_scale_factor": 1.0,
                    "bin_days": [],
                },
                200,
            )
            return

        calendar_name = "unknown"
        refresh_minutes = 0
        locale = ""
        dark_mode = False
        show_week_numbers = True
        kiosk_scale_factor = 1.0
        bin_days = []
        try:
            config = load_calendar_configuration()
            calendars = config.calendars
            refresh_minutes = config.refresh_minutes
            strip_person_prefixes = config.strip_person_prefixes
            locale = config.locale
            dark_mode = config.dark_mode
            show_week_numbers = config.show_week_numbers
            kiosk_scale_factor = config.kiosk_scale_factor
            bin_days = [
                {
                    "name": bin_day.name,
                    "emoji": bin_day.emoji,
                    "color": bin_day.color,
                    "weekday": bin_day.weekday,
                    "frequency": bin_day.frequency,
                }
                for bin_day in config.bin_days
            ]
            birthdays = build_birthdays(
                range_start, range_end, calendars[0].people
            )
            events = []
            for calendar in calendars:
                calendar_name = calendar.name
                provider = CALENDAR_PROVIDERS[calendar.calendar_type]
                events.extend(
                    apply_calendar_colors(
                        provider.fetch_events(
                            calendar.url,
                            calendar.username,
                            calendar.password,
                            range_start,
                            range_end,
                        ),
                        calendar,
                        strip_person_prefixes,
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
                    "locale": locale,
                    "dark_mode": dark_mode,
                    "show_week_numbers": show_week_numbers,
                    "kiosk_scale_factor": kiosk_scale_factor,
                    "bin_days": bin_days,
                },
                502,
            )
            return
        except (URLError, TimeoutError, OSError) as error:
            self._send_json(
                {
                    "error": f"Could not load calendar '{calendar_name}': {error}",
                    "refresh_minutes": refresh_minutes,
                    "locale": locale,
                    "dark_mode": dark_mode,
                    "show_week_numbers": show_week_numbers,
                    "kiosk_scale_factor": kiosk_scale_factor,
                    "bin_days": bin_days,
                },
                502,
            )
            return
        events.sort(key=lambda event: event["start"])
        self._send_json(
            {
                "events": events,
                "birthdays": birthdays,
                "refresh_minutes": refresh_minutes,
                "locale": locale,
                "dark_mode": dark_mode,
                "show_week_numbers": show_week_numbers,
                "kiosk_scale_factor": kiosk_scale_factor,
                "bin_days": bin_days,
            },
            200,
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
