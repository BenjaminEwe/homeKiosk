import unittest
from unittest.mock import patch

from server import fetch_calendar, parse_calendar, validate_feed_url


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


if __name__ == "__main__":
    unittest.main()
