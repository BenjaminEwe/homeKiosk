import re
from datetime import date


MAX_CALENDAR_RANGE_DAYS = 62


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
