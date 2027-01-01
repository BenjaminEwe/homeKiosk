import base64
import json
import unittest
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import urlopen as request_urlopen
from unittest.mock import Mock, call, patch

from caldav_calendar import CalDAVRedirectHandler, fetch_events as fetch_caldav_events
from holiday_calendar import calendar_url as holiday_calendar_url
from holiday_calendar import fetch_events as fetch_holiday_events
from icloud_calendar import (
    MAX_FEED_BYTES,
    _read_bounded_response,
    fetch_calendar,
    fetch_caldav_calendar,
    parse_calendar,
    validate_feed_url,
    validate_icloud_url,
)
from server import (
    BinDayConfig,
    CalendarConfig,
    CalendarConfigError,
    KioskHandler,
    PersonConfig,
    ServerConfig,
    apply_calendar_colors,
    build_mock_events,
    load_calendar_configuration,
    load_calendar_configs,
    validate_calendar_range,
    build_birthdays,
)


class CalendarConfigTests(unittest.TestCase):
    def test_loads_weekly_odd_and_even_bin_day_schedules(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[bin_day.general]\n"
                "name = General waste\n"
                "emoji = 🗑️\n"
                "color = #777777\n"
                "weekday = Monday\n"
                "frequency = weekly\n"
                "[bin_day.recycling]\n"
                "emoji = ♻️\n"
                "color = green\n"
                "weekday = Thursday\n"
                "frequency = evens\n"
                "[bin_day.compost]\n"
                "weekday = Friday\n"
                "frequency = odds\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertEqual(
                    load_calendar_configuration().bin_days,
                    (
                        BinDayConfig(
                            "General waste", "🗑️", "#777777", 0, "weekly"
                        ),
                        BinDayConfig(
                            "Recycling", "♻️", "green", 3, "evens"
                        ),
                        BinDayConfig(
                            "Compost", "🗑️", "#64748b", 4, "odds"
                        ),
                    ),
                )

    def test_rejects_invalid_bin_day_settings(self):
        for option, value in (
            ("weekday", "Funday"),
            ("frequency", "monthly"),
            ("frequency", "fortnightly"),
            ("color", "url(javascript:alert(1))"),
        ):
            with self.subTest(option=option, value=value), TemporaryDirectory() as directory:
                (Path(directory) / "calendar.ini").write_text(
                    "[calendar]\ntype = icloud\n"
                    "url = https://p12-caldav.icloud.com/published/2/example\n"
                    "[bin_day.general]\n"
                    "weekday = Monday\n"
                    f"{option} = {value}\n",
                    encoding="utf-8",
                )
                with patch("server.ROOT", Path(directory)):
                    with self.assertRaises(CalendarConfigError):
                        load_calendar_configuration()

    def test_rejects_legacy_week_option(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[bin_day.general]\n"
                "weekday = Monday\n"
                "frequency = evens\n"
                "week = even\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(
                    CalendarConfigError, "no longer supported"
                ):
                    load_calendar_configuration()

    def test_refresh_rate_defaults_to_zero_and_can_be_configured(self):
        with TemporaryDirectory() as directory:
            config_file = Path(directory) / "calendar.ini"
            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\nrefresh-rate = 15\nlocale = de-DE\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                config = load_calendar_configuration()
                self.assertEqual(config.refresh_minutes, 15)
                self.assertEqual(config.locale, "de-DE")
                self.assertFalse(config.dark_mode)
                self.assertTrue(config.show_week_numbers)

            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\nrefresh-rate = 0\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                config = load_calendar_configuration()
                self.assertEqual(config.refresh_minutes, 0)
                self.assertEqual(config.locale, "")
                self.assertFalse(config.dark_mode)

            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                config = load_calendar_configuration()
                self.assertEqual(config.refresh_minutes, 0)
                self.assertTrue(config.strip_person_prefixes)

            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\nstrip-person-prefixes = false\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertFalse(
                    load_calendar_configuration().strip_person_prefixes
                )

    def test_rejects_invalid_refresh_rate(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\nrefresh-rate = -1\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(
                    CalendarConfigError, "non-negative integer"
                ):
                    load_calendar_configuration()

    def test_kiosk_scale_factor_defaults_to_one_and_can_be_configured(self):
        with TemporaryDirectory() as directory:
            config_file = Path(directory) / "calendar.ini"
            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertEqual(
                    load_calendar_configuration().kiosk_scale_factor, 1.0
                )

            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\nkiosk-scale-factor = 1.25\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertEqual(
                    load_calendar_configuration().kiosk_scale_factor, 1.25
                )

    def test_rejects_invalid_kiosk_scale_factor(self):
        for value in ("not-a-number", "0", "-1", "nan", "inf"):
            with self.subTest(value=value), TemporaryDirectory() as directory:
                (Path(directory) / "calendar.ini").write_text(
                    "[calendar]\ntype = icloud\n"
                    "url = https://p12-caldav.icloud.com/published/2/example\n"
                    f"[settings]\nkiosk-scale-factor = {value}\n",
                    encoding="utf-8",
                )
                with patch("server.ROOT", Path(directory)):
                    with self.assertRaisesRegex(
                        CalendarConfigError, "kiosk-scale-factor"
                    ):
                        load_calendar_configuration()

    def test_rejects_invalid_person_prefix_setting(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\nstrip-person-prefixes = sometimes\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "boolean"):
                    load_calendar_configuration()

    def test_dark_mode_setting_can_be_enabled_and_rejects_invalid_values(self):
        with TemporaryDirectory() as directory:
            config_file = Path(directory) / "calendar.ini"
            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\ndark-mode = true\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertTrue(load_calendar_configuration().dark_mode)

            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\ndark-mode = sometimes\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "dark-mode"):
                    load_calendar_configuration()

    def test_week_numbers_default_to_enabled_and_can_be_disabled(self):
        with TemporaryDirectory() as directory:
            config_file = Path(directory) / "calendar.ini"
            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertTrue(
                    load_calendar_configuration().show_week_numbers
                )

            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\nshow-week-numbers = false\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertFalse(
                    load_calendar_configuration().show_week_numbers
                )

            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\nshow-week-numbers = sometimes\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "show-week-numbers"):
                    load_calendar_configuration()

    def test_rejects_invalid_locale_setting(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "[settings]\nlocale = not a locale\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "BCP 47"):
                    load_calendar_configuration()

    def test_loads_and_normalizes_url_from_config_file(self):
        with TemporaryDirectory() as directory:
            config_file = Path(directory) / "calendar.ini"
            config_file.write_text(
                "[calendar]\ntype = icloud\n"
                "url = webcal://p12-caldav.icloud.com/published/2/example\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertEqual(
                    load_calendar_configs(),
                    [
                        CalendarConfig(
                            "calendar",
                            "icloud",
                            "https://p12-caldav.icloud.com/published/2/example",
                            "",
                            "",
                        )
                    ],
                )

    def test_missing_config_file_has_clear_error(self):
        with TemporaryDirectory() as directory, patch(
            "server.ROOT", Path(directory)
        ):
            with self.assertRaisesRegex(CalendarConfigError, "is missing"):
                load_calendar_configs()

    def test_rejects_invalid_url_in_config_file(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\ntype = icloud\nurl = https://example.com/calendar\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "supported Apple"):
                    load_calendar_configs()

    def test_loads_credentials_from_local_config_file(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\n"
                "type = icloud\n"
                "url = https://p107-caldav.icloud.com/foo/calendars/bar\n"
                "username = person@example.com\n"
                "password = abcd-efgh-%ijkl-mnop\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertEqual(
                    load_calendar_configs(),
                    [
                        CalendarConfig(
                            "calendar",
                            "icloud",
                            "https://p107-caldav.icloud.com/foo/calendars/bar",
                            "person@example.com",
                            "abcd-efgh-%ijkl-mnop",
                        )
                    ],
                )

    def test_loads_generic_caldav_calendar_with_credentials(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.home]\n"
                "type = caldav\n"
                "url = http://radicale.local:5232/user/calendar/\n"
                "username = kiosk\n"
                "password = secret\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertEqual(
                    load_calendar_configs(),
                    [
                        CalendarConfig(
                            "home",
                            "caldav",
                            "http://radicale.local:5232/user/calendar/",
                            "kiosk",
                            "secret",
                        )
                    ],
                )

    def test_loads_holiday_calendar_from_locale_without_a_url(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.holidays]\n"
                "type = holiday\n"
                "locale = danish\n"
                "language = da\n"
                "color = green\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                calendar = load_calendar_configs()[0]

        self.assertEqual(calendar.calendar_type, "holiday")
        self.assertEqual(calendar.url, holiday_calendar_url("danish", "da"))
        self.assertEqual(calendar.color, "green")

    def test_holiday_calendar_language_defaults_to_english(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.holidays]\ntype = holiday\nlocale = danish\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                calendar = load_calendar_configs()[0]

        self.assertEqual(calendar.url, holiday_calendar_url("danish"))

    def test_holiday_calendar_requires_a_valid_locale(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.holidays]\ntype = holiday\nlocale = ../danish\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "holiday locale"):
                    load_calendar_configs()

    def test_holiday_calendar_rejects_invalid_language(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.holidays]\n"
                "type = holiday\n"
                "locale = danish\n"
                "language = ../da\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "language"):
                    load_calendar_configs()

    def test_generic_caldav_requires_credentials_and_valid_url(self):
        for config, message in (
            (
                "[calendar]\ntype = caldav\n"
                "url = https://radicale.example/user/calendar/\n",
                "require username and password",
            ),
            (
                "[calendar]\ntype = caldav\n"
                "url = ftp://radicale.example/user/calendar/\n"
                "username = kiosk\npassword = secret\n",
                "valid HTTP or HTTPS",
            ),
        ):
            with self.subTest(message=message), TemporaryDirectory() as directory:
                (Path(directory) / "calendar.ini").write_text(
                    config, encoding="utf-8"
                )
                with patch("server.ROOT", Path(directory)):
                    with self.assertRaisesRegex(CalendarConfigError, message):
                        load_calendar_configs()

    def test_private_calendar_requires_username_and_password(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\ntype = icloud\n"
                "url = https://p107-caldav.icloud.com/foo/calendars/bar\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(
                    CalendarConfigError, "username and password"
                ):
                    load_calendar_configs()

    def test_rejects_unknown_calendar_type(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\ntype = future\nurl = https://p12-caldav.icloud.com/calendar\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(
                    CalendarConfigError, "Unsupported calendar type"
                ):
                    load_calendar_configs()

    def test_loads_multiple_named_calendar_sections(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.home]\n"
                "type = icloud\n"
                "url = https://p107-caldav.icloud.com/home\n"
                "username = person@example.com\n"
                "password = home-password\n\n"
                "[calendar.shared]\n"
                "type = icloud\n"
                "url = https://p107-caldav.icloud.com/shared\n"
                "username = person@example.com\n"
                "password = shared-password\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertEqual(
                    [calendar.name for calendar in load_calendar_configs()],
                    ["home", "shared"],
                )

    def test_loads_calendar_wide_and_prefix_colors(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.family]\n"
                "type = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "color = green\n"
                "color-red = Dad, John\n"
                "color-blue = Mom, Jane\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                calendar = load_calendar_configs()[0]

        self.assertEqual(calendar.color, "green")
        self.assertEqual(
            calendar.prefix_colors,
            (("Dad", "red"), ("John", "red"), ("Mom", "blue"), ("Jane", "blue")),
        )

    def test_loads_shared_person_configuration_and_calendar_matching(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.family]\n"
                "type = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "match-people = true\n\n"
                "[person.dad]\n"
                "color = red\n"
                "emoji = 👨\n"
                "prefixes = Dad, Father, John\n"
                "birthday = 1980-03-30\n\n"
                "[person.mom]\n"
                "color = blue\n"
                "emoji = 👩\n"
                "prefixes = Mom, Mother, Jane\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                config = load_calendar_configuration()
                calendars = config.calendars
                strip_prefixes = config.strip_person_prefixes

        self.assertTrue(strip_prefixes)
        self.assertTrue(calendars[0].match_people)
        self.assertEqual(
            calendars[0].people,
            (
                PersonConfig(
                    "dad",
                    "red",
                    "👨",
                    ("Dad", "Father", "John"),
                    date(1980, 3, 30),
                ),
                PersonConfig("mom", "blue", "👩", ("Mom", "Mother", "Jane")),
            ),
        )

    def test_person_matching_defaults_to_disabled_and_rejects_invalid_setting(self):
        config_file_text = (
            "[calendar.family]\n"
            "type = icloud\n"
            "url = https://p12-caldav.icloud.com/published/2/example\n"
        )
        with TemporaryDirectory() as directory:
            config_file = Path(directory) / "calendar.ini"
            config_file.write_text(config_file_text, encoding="utf-8")
            with patch("server.ROOT", Path(directory)):
                self.assertFalse(load_calendar_configs()[0].match_people)

            config_file.write_text(
                config_file_text + "match-people = sometimes\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "match-people"):
                    load_calendar_configs()

    def test_person_birthday_requires_a_real_iso_date(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.family]\n"
                "type = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n\n"
                "[person.dad]\n"
                "color = red\n"
                "emoji = 👨\n"
                "prefixes = Dad\n"
                "birthday = 2020-02-30\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "valid date"):
                    load_calendar_configs()

    def test_rejects_person_rules_in_calendar_sections(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.family]\n"
                "type = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "person-dad = red | 👨 | Dad\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, r"\[person.NAME\]"):
                    load_calendar_configs()

    def test_rejects_invalid_calendar_color(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar]\n"
                "type = icloud\n"
                "url = https://p12-caldav.icloud.com/published/2/example\n"
                "color = red; background: blue\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "CSS color"):
                    load_calendar_configs()


class CalDAVFetchTests(unittest.TestCase):
    def test_generic_caldav_sends_credentials_and_parses_calendar_data(self):
        response_body = b"""<D:multistatus xmlns:D="DAV:"
 xmlns:C="urn:ietf:params:xml:ns:caldav">
  <D:response><D:propstat><D:prop><C:calendar-data>BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261228
SUMMARY:Radicale event
END:VEVENT
END:VCALENDAR</C:calendar-data></D:prop></D:propstat></D:response>
</D:multistatus>"""
        with patch("caldav_calendar.build_opener") as build_opener:
            response = (
                build_opener.return_value.open.return_value
                .__enter__.return_value
            )
            response.headers = {}
            response.read.return_value = response_body
            events = fetch_caldav_events(
                "http://radicale.local:5232/user/calendar/",
                "kiosk",
                "secret",
                "2026-12-01",
                "2027-01-15",
            )

        request = build_opener.return_value.open.call_args.args[0]
        self.assertEqual(request.get_method(), "REPORT")
        self.assertEqual(
            request.get_header("Authorization"),
            "Basic " + base64.b64encode(b"kiosk:secret").decode("ascii"),
        )
        self.assertEqual(events[0]["summary"], "Radicale event")

    def test_generic_caldav_does_not_follow_cross_origin_redirects(self):
        request = Mock(full_url="https://radicale.example/calendar")
        response = Mock()
        self.assertIsNone(
            CalDAVRedirectHandler().redirect_request(
                request,
                response,
                307,
                "Temporary Redirect",
                {},
                "https://other.example/calendar",
            )
        )

    def test_sends_authenticated_report_and_parses_calendar_data(self):
        response_body = b"""<D:multistatus xmlns:D="DAV:"
 xmlns:C="urn:ietf:params:xml:ns:caldav">
  <D:response><D:propstat><D:prop><C:calendar-data>BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261228
SUMMARY:Private event
END:VEVENT
END:VCALENDAR</C:calendar-data></D:prop></D:propstat></D:response>
</D:multistatus>"""
        with patch("icloud_calendar.build_opener") as build_opener:
            response = (
                build_opener.return_value.open.return_value
                .__enter__.return_value
            )
            response.headers = {}
            response.read.return_value = response_body
            events = fetch_caldav_calendar(
                "https://p107-caldav.icloud.com/foo/calendars/bar",
                "person@example.com",
                "abcd-efgh-ijkl-mnop",
                "2026-12-01",
                "2027-01-15",
            )

        request = build_opener.return_value.open.call_args.args[0]
        self.assertEqual(request.get_method(), "REPORT")
        self.assertIn(b' start="20261201T000000Z" end="20270115T000000Z"', request.data)
        self.assertEqual(
            request.get_header("Authorization"),
            "Basic "
            + base64.b64encode(
                b"person@example.com:abcd-efgh-ijkl-mnop"
            ).decode("ascii"),
        )
        self.assertEqual(events[0]["summary"], "Private event")
        self.assertTrue(events[0]["all_day"])


class CalendarRangeTests(unittest.TestCase):
    def test_formats_range_for_caldav_and_rejects_invalid_ranges(self):
        self.assertEqual(
            validate_calendar_range("2026-12-01", "2027-01-15"),
            ("20261201T000000Z", "20270115T000000Z"),
        )
        for start, end in (
            ("2026-12-01", "2026-12-01"),
            ("2026-12-02", "2026-12-01"),
            ("invalid", "2026-12-01"),
            ("2026-12-01", "2027-02-02"),
        ):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                validate_calendar_range(start, end)


class BoundedResponseTests(unittest.TestCase):
    def test_reports_exact_size_overage_from_content_length(self):
        response = Mock()
        response.headers = {"Content-Length": str(MAX_FEED_BYTES + 8192)}
        with self.assertRaisesRegex(ValueError, "8,192 bytes above"):
            _read_bounded_response(response, "CalDAV response")
        response.read.assert_not_called()

    def test_reports_minimum_overage_when_size_is_unknown(self):
        response = Mock()
        response.headers = {}
        response.read.return_value = b"x" * (MAX_FEED_BYTES + 1)
        with self.assertRaisesRegex(ValueError, "at least 1 byte"):
            _read_bounded_response(response, "CalDAV response")


class FeedUrlTests(unittest.TestCase):
    def test_accepts_https_icloud_subscription(self):
        url = "https://p12-caldav.icloud.com/published/2/example"
        self.assertEqual(validate_feed_url(url), url)

    def test_converts_webcal_subscription_to_https(self):
        self.assertEqual(
            validate_feed_url("webcal://p12-caldav.icloud.com/published/2/example"),
            "https://p12-caldav.icloud.com/published/2/example",
        )

    def test_fetch_uses_normalized_webcal_url(self):
        with patch("icloud_calendar.build_opener") as build_opener:
            response = build_opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b""
            self.assertEqual(
                fetch_calendar("webcal://p12-caldav.icloud.com/published/2/example"),
                [],
            )
        request = build_opener.return_value.open.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://p12-caldav.icloud.com/published/2/example",
        )

    def test_public_feed_filters_events_to_requested_range(self):
        feed = b"""BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261231
DTEND;VALUE=DATE:20270102
SUMMARY:Overlapping
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261101
DTEND;VALUE=DATE:20261102
SUMMARY:Outside
END:VEVENT
END:VCALENDAR
"""
        with patch("icloud_calendar.build_opener") as build_opener:
            response = build_opener.return_value.open.return_value.__enter__.return_value
            response.headers = {}
            response.read.return_value = feed
            events = fetch_calendar(
                "https://p12-caldav.icloud.com/published/2/example",
                "2027-01-01",
                "2027-01-08",
            )

        self.assertEqual([event["summary"] for event in events], ["Overlapping"])

    def test_rejects_non_icloud_or_insecure_urls(self):
        for url in (
            "http://p12-caldav.icloud.com/calendar",
            "https://example.com/calendar",
            "https://icloud.com.evil.example/calendar",
            "https://127.0.0.1.icloud.com/calendar",
            "https://www.icloud.com/calendar",
            "https://user@p12-caldav.icloud.com/calendar",
            "https://p12-caldav.icloud.com:8443/calendar",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_feed_url(url)

    def test_rejects_private_caldav_paths(self):
        with self.assertRaisesRegex(ValueError, "public Apple"):
            validate_feed_url("https://p107-caldav.icloud.com/foo/calendars/bar")

    def test_accepts_private_icloud_caldav_url_for_authenticated_access(self):
        url = "https://p107-caldav.icloud.com/foo/calendars/bar"
        self.assertEqual(validate_icloud_url(url), url)


class CalendarParsingTests(unittest.TestCase):
    def test_parses_all_day_and_timed_events_and_unfolds_summary(self):
        content = b"""BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261228
DTEND;VALUE=DATE:20261229
SUMMARY:Holiday\\, family
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/Los_Angeles:20261228T093000
DTEND;TZID=America/Los_Angeles:20261228T103000
SUMMARY:Planning meeting that is
 continues
END:VEVENT
END:VCALENDAR
"""
        events = parse_calendar(content)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["summary"], "Holiday, family")
        self.assertTrue(events[0]["all_day"])
        self.assertEqual(events[0]["start"], "2026-12-28")
        self.assertFalse(events[1]["all_day"])
        self.assertEqual(events[1]["summary"], "Planning meeting that iscontinues")
        self.assertTrue(events[1]["start"].endswith("-08:00"))

    def test_skips_events_without_a_valid_start(self):
        content = b"""BEGIN:VCALENDAR
BEGIN:VEVENT
SUMMARY:No date
END:VEVENT
BEGIN:VEVENT
DTSTART:invalid
SUMMARY:Bad date
END:VEVENT
END:VCALENDAR
"""
        self.assertEqual(parse_calendar(content), [])

    def test_all_day_event_without_end_defaults_to_one_day(self):
        events = parse_calendar(
            b"BEGIN:VEVENT\nDTSTART;VALUE=DATE:20261228\nSUMMARY:Birthday\nEND:VEVENT\n"
        )
        self.assertEqual(events[0]["end"], "2026-12-29")


class HolidayCalendarTests(unittest.TestCase):
    def test_fetches_google_holiday_feed_and_filters_to_requested_dates(self):
        feed = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261231
SUMMARY:Previous day
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20270101
SUMMARY:Nytårsdag
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20270103
SUMMARY:Outside end
END:VEVENT
END:VCALENDAR
""".encode("utf-8")
        with patch("holiday_calendar.urlopen") as urlopen:
            response = urlopen.return_value.__enter__.return_value
            response.headers = {}
            response.read.return_value = feed
            events = fetch_holiday_events(
                holiday_calendar_url("danish", "da"),
                "",
                "",
                "2027-01-01",
                "2027-01-03",
            )

        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://calendar.google.com/calendar/ical/"
            "da.danish.official%23holiday%40group.v.calendar.google.com/"
            "public/basic.ics",
        )
        self.assertEqual(
            events,
            [
                {
                    "summary": "Nytårsdag",
                    "start": "2027-01-01",
                    "end": "2027-01-02",
                    "all_day": True,
                }
            ],
        )

    def test_api_uses_configured_holiday_language_and_color(self):
        feed = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;VALUE=DATE:20270101
SUMMARY:Nytårsdag
END:VEVENT
END:VCALENDAR
""".encode("utf-8")
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[calendar.holiday]\n"
                "type = holiday\n"
                "locale = danish\n"
                "language = da\n"
                "color = yellow\n"
                "[settings]\nkiosk-scale-factor = 1.2\n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)), patch(
                "holiday_calendar.urlopen"
            ) as urlopen:
                response = urlopen.return_value.__enter__.return_value
                response.headers = {}
                response.read.return_value = feed
                mock_server = ThreadingHTTPServer(
                    ("127.0.0.1", 0), KioskHandler
                )
                thread = Thread(target=mock_server.serve_forever)
                thread.start()
                try:
                    with request_urlopen(
                        f"http://127.0.0.1:{mock_server.server_port}/api/events"
                        "?start=2027-01-01&end=2027-01-08"
                    ) as api_response:
                        result = json.loads(api_response.read())
                finally:
                    mock_server.shutdown()
                    thread.join()
                    mock_server.server_close()

        event = result["events"][0]
        self.assertEqual(event["summary"], "Nytårsdag")
        self.assertEqual(event["color"], "yellow")
        self.assertEqual(result["kiosk_scale_factor"], 1.2)
        self.assertIn("da.danish.official", urlopen.call_args.args[0].full_url)


class CalendarHandlerTests(unittest.TestCase):
    def test_replaces_multiple_person_prefixes_and_keeps_striping_colors(self):
        calendar = CalendarConfig(
            "family",
            "icloud",
            "https://p12-caldav.icloud.com/published/2/example",
            "",
            "",
            people=(
                PersonConfig("dad", "red", "👨", ("Dad", "Father", "S")),
                PersonConfig("mom", "blue", "👩", ("Mom", "Mother", "K")),
            ),
            match_people=True,
        )
        events = apply_calendar_colors(
            [
                {"summary": "Mom and dad shopping"},
                {"summary": "S + K skiing"},
                {"summary": "Mommy shopping"},
            ],
            calendar,
        )

        self.assertEqual(events[0]["summary"], "👩 👨 Shopping")
        self.assertEqual(events[0]["colors"], ["blue", "red"])
        self.assertEqual(events[1]["summary"], "👨 👩 Skiing")
        self.assertEqual(events[1]["colors"], ["red", "blue"])
        self.assertEqual(events[2]["summary"], "Mommy shopping")
        self.assertNotIn("color", events[2])

    def test_person_prefix_matching_is_disabled_without_calendar_option(self):
        calendar = CalendarConfig(
            "family",
            "icloud",
            "https://p12-caldav.icloud.com/published/2/example",
            "",
            "",
            people=(PersonConfig("dad", "red", "👨", ("Dad",)),),
        )

        event = apply_calendar_colors(
            [{"summary": "Dad dinner"}], calendar
        )[0]

        self.assertEqual(event["summary"], "Dad dinner")
        self.assertNotIn("color", event)

    def test_person_prefix_stripping_can_be_disabled(self):
        calendar = CalendarConfig(
            "family",
            "icloud",
            "https://p12-caldav.icloud.com/published/2/example",
            "",
            "",
            people=(
                PersonConfig("dad", "red", "👨", ("Dad",)),
                PersonConfig("mom", "blue", "👩", ("Mom",)),
            ),
            match_people=True,
        )

        event = apply_calendar_colors(
            [{"summary": "Mom and dad shopping"}],
            calendar,
            strip_person_prefixes=False,
        )[0]

        self.assertEqual(event["summary"], "👩 👨 Mom and dad shopping")
        self.assertEqual(event["colors"], ["blue", "red"])

    def test_api_uses_configured_person_prefix_stripping_setting(self):
        handler = object.__new__(KioskHandler)
        handler.path = "/api/events?start=2026-12-01&end=2027-01-15"
        handler.server = Mock(mock_mode=False)
        handler._send_json = Mock()
        calendar = CalendarConfig(
            "family",
            "icloud",
            "https://p12-caldav.icloud.com/published/2/example",
            "",
            "",
            people=(
                PersonConfig("mom", "blue", "👩", ("Mom",), date(2000, 1, 1)),
            ),
            match_people=True,
        )
        with patch(
            "server.load_calendar_configuration",
            return_value=ServerConfig(
                (calendar,), 0, False, "da-DK", False, True
            ),
        ), patch(
            "server.icloud_calendar.fetch_events",
            return_value=[{"start": "2026-12-01", "summary": "Mom shopping"}],
        ):
            handler._get_events()

        self.assertEqual(
            handler._send_json.call_args.args[0]["events"][0]["summary"],
            "👩 Mom shopping",
        )
        self.assertEqual(
            handler._send_json.call_args.args[0]["birthdays"],
            [
                {
                    "date": "2027-01-01",
                    "name": "mom",
                    "emoji": "👩",
                    "age": 27,
                }
            ],
        )
        self.assertEqual(handler._send_json.call_args.args[0]["locale"], "da-DK")

    def test_applies_calendar_and_prefix_colors_to_event_titles(self):
        handler = object.__new__(KioskHandler)
        handler.path = "/api/events?start=2026-12-01&end=2027-01-15"
        handler.server = Mock(mock_mode=False)
        handler._send_json = Mock()
        calendar = CalendarConfig(
            "family",
            "icloud",
            "https://p12-caldav.icloud.com/published/2/example",
            "",
            "",
            "green",
            (("John", "red"), ("John Smith", "blue")),
        )
        source_events = [
            {"start": "2026-12-01", "summary": "John swimming"},
            {"start": "2026-12-02", "summary": "Johnathan swimming"},
            {"start": "2026-12-03", "summary": "jOHN Smith dinner"},
        ]
        with patch(
            "server.load_calendar_configuration",
            return_value=ServerConfig(
                (calendar,), 0, True, "", True, True
            ),
        ), patch(
            "server.icloud_calendar.fetch_events", return_value=source_events
        ):
            handler._get_events()

        events = handler._send_json.call_args.args[0]["events"]
        self.assertTrue(handler._send_json.call_args.args[0]["dark_mode"])
        self.assertEqual(
            events,
            [
                {
                    "start": "2026-12-01",
                    "summary": "John swimming",
                    "color": "red",
                },
                {
                    "start": "2026-12-02",
                    "summary": "Johnathan swimming",
                    "color": "green",
                },
                {
                    "start": "2026-12-03",
                    "summary": "jOHN Smith dinner",
                    "color": "blue",
                },
            ],
        )
        self.assertEqual(source_events[0]["summary"], "John swimming")

    def test_api_combines_events_from_every_configured_calendar(self):
        handler = object.__new__(KioskHandler)
        handler.path = "/api/events?start=2026-12-01&end=2027-01-15"
        handler.server = Mock(mock_mode=False)
        handler._send_json = Mock()
        calendars = [
            CalendarConfig(
                "public",
                "icloud",
                "https://p12-caldav.icloud.com/published/2/example",
                "",
                "",
            ),
            CalendarConfig(
                "private",
                "icloud",
                "https://p107-caldav.icloud.com/home",
                "person@example.com",
                "app-password",
            ),
        ]
        public_event = {"start": "2026-12-05", "summary": "Public"}
        private_event = {"start": "2026-12-04", "summary": "Private"}

        with patch(
            "server.load_calendar_configuration",
            return_value=ServerConfig(
                tuple(calendars), 15, True, "", False, True,
                bin_days=(
                    BinDayConfig("Recycling", "♻️", "green", 3, "evens"),
                ),
            ),
        ), patch(
            "server.icloud_calendar.fetch_events",
            side_effect=[[public_event], [private_event]],
        ) as fetch_events:
            handler._get_events()

        fetch_events.assert_has_calls(
            [
                call(
                    calendars[0].url,
                    calendars[0].username,
                    calendars[0].password,
                    "2026-12-01",
                    "2027-01-15",
                ),
                call(
                    calendars[1].url,
                    calendars[1].username,
                    calendars[1].password,
                    "2026-12-01",
                    "2027-01-15",
                ),
            ]
        )
        handler._send_json.assert_called_once_with(
            {
                "events": [private_event, public_event],
                "birthdays": [],
                "refresh_minutes": 15,
                "locale": "",
                "dark_mode": False,
                "show_week_numbers": True,
                "kiosk_scale_factor": 1.0,
                "bin_days": [
                    {
                        "name": "Recycling",
                        "emoji": "♻️",
                        "color": "green",
                        "weekday": 3,
                        "frequency": "evens",
                    }
                ],
            },
            200,
        )

    def test_403_identifies_the_calendar_with_access_denied(self):
        handler = object.__new__(KioskHandler)
        handler.path = "/api/events?start=2026-12-01&end=2027-01-15"
        handler.server = Mock(mock_mode=False)
        handler._send_json = Mock()
        calendar = CalendarConfig(
            "family",
            "icloud",
            "https://p107-caldav.icloud.com/home",
            "person@example.com",
            "app-password",
        )
        forbidden = HTTPError(
            "https://p107-caldav.icloud.com/home", 403, "Forbidden", {}, None
        )
        with patch(
            "server.load_calendar_configuration",
            return_value=ServerConfig(
                (calendar,), 10, True, "da-DK", True, False
            ),
        ), patch(
            "server.icloud_calendar.fetch_caldav_calendar",
            side_effect=forbidden,
        ):
            handler._get_events()

        response = handler._send_json.call_args.args[0]
        self.assertIn("family", response["error"])
        self.assertEqual(response["refresh_minutes"], 10)
        self.assertEqual(response["locale"], "da-DK")
        self.assertTrue(response["dark_mode"])
        self.assertFalse(response["show_week_numbers"])
        self.assertIn("CalDAV URL is current", response["error"])
        handler._send_json.assert_called_once_with(response, 502)

    def test_builds_birthday_indicators_with_the_age_for_that_year(self):
        people = (
            PersonConfig("dad", "red", "👨", ("Dad",), date(2000, 1, 1)),
            PersonConfig("mom", "blue", "👩", ("Mom",), date(2004, 2, 29)),
            PersonConfig("friend", "green", "🎈", ("Friend",)),
        )

        birthdays = build_birthdays("2026-12-28", "2027-03-01", people)

        self.assertEqual(
            birthdays,
            [
                {
                    "date": "2027-01-01",
                    "name": "dad",
                    "emoji": "👨",
                    "age": 27,
                }
            ],
        )

    def test_sends_json_response_body(self):
        handler = object.__new__(KioskHandler)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = Mock()

        handler._send_json({"events": []}, 200)

        handler.send_response.assert_called_once_with(200)
        handler.wfile.write.assert_called_once_with(b'{"events": []}')


class MockCalendarTests(unittest.TestCase):
    def test_mock_events_cover_week_spanning_and_overlapping_cases(self):
        events = build_mock_events(date(2026, 12, 28))
        trip = next(event for event in events if event["summary"] == "Five-day trip")
        weekend_stay = next(event for event in events if event["summary"] == "Weekend stay")
        timed = next(event for event in events if event["summary"] == "Timed Event")
        timed_multiday = next(
            event for event in events if event["summary"] == "Multi-day timed event"
        )
        single = next(event for event in events if event["summary"] == "Single day")

        trip_start = date.fromisoformat(trip["start"])
        trip_last_day = date.fromisoformat(trip["end"]) - timedelta(days=1)
        weekend_start = date.fromisoformat(weekend_stay["start"])
        single_day = date.fromisoformat(single["start"])
        self.assertEqual(trip_start.weekday(), 4)
        self.assertGreater(weekend_start, trip_start)
        self.assertLessEqual(weekend_start, trip_last_day)
        self.assertNotEqual(trip_start.isocalendar().week, trip_last_day.isocalendar().week)
        self.assertTrue(trip["all_day"])
        self.assertTrue(weekend_stay["all_day"])
        self.assertTrue(single["all_day"])
        self.assertEqual(
            (date.fromisoformat(single["end"]) - date.fromisoformat(single["start"])).days,
            1,
        )
        self.assertEqual(date.fromisoformat(timed["start"][:10]), single_day)
        self.assertEqual(timed["start"], f"{single_day.isoformat()}T11:00:00")
        self.assertEqual(timed["end"], f"{single_day.isoformat()}T18:00:00")
        self.assertFalse(timed["all_day"])
        self.assertEqual(timed_multiday["start"], f"{trip_start.isoformat()}T11:00:00")
        self.assertEqual(
            timed_multiday["end"],
            f"{(trip_start + timedelta(days=2)).isoformat()}T18:00:00",
        )
        self.assertFalse(timed_multiday["all_day"])
        long_timed_events = [
            event for event in events
            if not event["all_day"] and len(event["summary"]) >= 70
        ]
        self.assertGreaterEqual(len(long_timed_events), 2)
        overnight = next(
            event for event in events if event["summary"] == "Overnight support window"
        )
        self.assertLess(overnight["start"], overnight["end"])
        self.assertNotEqual(overnight["start"][:10], overnight["end"][:10])

    def test_mock_api_does_not_load_calendar_configuration(self):
        handler = object.__new__(KioskHandler)
        handler.path = "/api/events?start=2026-12-01&end=2027-01-15"
        handler.server = Mock(mock_mode=True)
        handler._send_json = Mock()
        mock_events = [{"summary": "Mock event"}]

        with patch(
            "server.build_mock_events", return_value=mock_events
        ) as build_events, patch("server.load_calendar_configuration") as load_config:
            handler._get_events()

        build_events.assert_called_once_with()
        load_config.assert_not_called()
        handler._send_json.assert_called_once_with(
            {
                "events": mock_events,
                "birthdays": [],
                "refresh_minutes": 0,
                "locale": "",
                "show_week_numbers": True,
                "kiosk_scale_factor": 1.0,
                "bin_days": [],
            },
            200,
        )


if __name__ == "__main__":
    unittest.main()
