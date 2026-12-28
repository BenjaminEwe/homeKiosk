import base64
import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from server import (
    CalendarConfigError,
    KioskHandler,
    MAX_FEED_BYTES,
    _read_bounded_response,
    build_mock_events,
    fetch_caldav_calendar,
    fetch_calendar,
    load_calendar_credentials,
    load_calendar_url,
    parse_calendar,
    validate_calendar_range,
    validate_feed_url,
    validate_icloud_url,
)


class CalendarConfigTests(unittest.TestCase):
    def test_loads_and_normalizes_url_from_file(self):
        with TemporaryDirectory() as directory:
            config_file = Path(directory) / "calendar.url"
            config_file.write_text(
                " webcal://p12-caldav.icloud.com/published/2/example \n",
                encoding="utf-8",
            )
            with patch("server.ROOT", Path(directory)):
                self.assertEqual(
                    load_calendar_url(),
                    "https://p12-caldav.icloud.com/published/2/example",
                )

    def test_missing_config_file_has_clear_error(self):
        with TemporaryDirectory() as directory, patch(
            "server.ROOT", Path(directory)
        ):
            with self.assertRaisesRegex(CalendarConfigError, "is missing"):
                load_calendar_url()

    def test_rejects_invalid_url_in_config_file(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.url").write_text(
                "https://example.com/calendar", encoding="utf-8"
            )
            with patch("server.ROOT", Path(directory)):
                with self.assertRaisesRegex(CalendarConfigError, "supported Apple"):
                    load_calendar_url()

    def test_loads_credentials_from_local_json_file(self):
        credentials = {
            "username": "person@example.com",
            "app_specific_password": "abcd-efgh-ijkl-mnop",
        }
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.auth.json").write_text(
                json.dumps(credentials), encoding="utf-8"
            )
            with patch("server.ROOT", Path(directory)):
                self.assertEqual(
                    load_calendar_credentials(),
                    ("person@example.com", "abcd-efgh-ijkl-mnop"),
                )


class CalDAVFetchTests(unittest.TestCase):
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
        with patch("server.build_opener") as build_opener:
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
        with patch("server.build_opener") as build_opener:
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

        with patch("server.build_mock_events", return_value=mock_events) as build_events, patch(
            "server.load_calendar_url"
        ) as load_url:
            handler._get_events()

        build_events.assert_called_once_with()
        load_url.assert_not_called()
        handler._send_json.assert_called_once_with({"events": mock_events}, 200)


if __name__ == "__main__":
    unittest.main()
