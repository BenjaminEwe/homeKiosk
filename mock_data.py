"""Generated sample events for the mock calendar server."""

from datetime import date, datetime, time, timedelta


def build_mock_events(today=None):
    today = today or date.today()
    week_start = today - timedelta(days=(today.weekday() + 1) % 7)
    trip_start = week_start + timedelta(days=4)
    single_day = trip_start + timedelta(days=2)
    timed_day = single_day

    def timed_event(summary, start_day, start_time, end_time, end_day=None):
        end_day = end_day or start_day
        return {
            "summary": summary,
            "start": datetime.combine(start_day, start_time).isoformat(),
            "end": datetime.combine(end_day, end_time).isoformat(),
            "all_day": False,
        }

    return [
        {
            "summary": "Weekend stay",
            "start": (trip_start + timedelta(days=1)).isoformat(),
            "end": (trip_start + timedelta(days=4)).isoformat(),
            "all_day": True,
        },
        {
            "summary": "Five-day trip",
            "start": trip_start.isoformat(),
            "end": (trip_start + timedelta(days=5)).isoformat(),
            "all_day": True,
        },
        {
            "summary": "Timed Event",
            "start": datetime.combine(timed_day, time(11)).isoformat(),
            "end": datetime.combine(timed_day, time(18)).isoformat(),
            "all_day": False,
        },
        {
            "summary": "Multi-day timed event",
            "start": datetime.combine(trip_start, time(11)).isoformat(),
            "end": datetime.combine(trip_start + timedelta(days=2), time(18)).isoformat(),
            "all_day": False,
        },
        {
            "summary": "Single day",
            "start": single_day.isoformat(),
            "end": (single_day + timedelta(days=1)).isoformat(),
            "all_day": True,
        },
        {
            "summary": "Family reunion and shared cabin logistics for the whole extended family",
            "start": (week_start - timedelta(days=9)).isoformat(),
            "end": (week_start - timedelta(days=6)).isoformat(),
            "all_day": True,
        },
        {
            "summary": "Community open house",
            "start": (week_start + timedelta(days=9)).isoformat(),
            "end": (week_start + timedelta(days=10)).isoformat(),
            "all_day": True,
        },
        {
            "summary": "Regional conference",
            "start": (week_start + timedelta(days=3)).isoformat(),
            "end": (week_start + timedelta(days=8)).isoformat(),
            "all_day": True,
        },
        {
            "summary": "Inventory and room setup",
            "start": (week_start + timedelta(days=13)).isoformat(),
            "end": (week_start + timedelta(days=15)).isoformat(),
            "all_day": True,
        },
        timed_event(
            "Cross-team planning session covering launch dependencies, owner updates, and open decisions",
            week_start + timedelta(days=1),
            time(10),
            time(11, 30),
        ),
        timed_event(
            "Design review",
            week_start + timedelta(days=1),
            time(10, 30),
            time(11),
        ),
        timed_event(
            "Midnight handoff",
            week_start + timedelta(days=2),
            time(0, 15),
            time(0, 45),
        ),
        timed_event(
            "Late activity",
            week_start + timedelta(days=2),
            time(23, 30),
            time(23, 59),
        ),
        timed_event(
            "Reviewing the service migration checklist, rollback plan, and production readiness with the whole team",
            week_start + timedelta(days=9),
            time(9),
            time(10, 30),
        ),
        timed_event(
            "Overnight support window",
            week_start + timedelta(days=12),
            time(22),
            time(1),
            week_start + timedelta(days=13),
        ),
    ]
