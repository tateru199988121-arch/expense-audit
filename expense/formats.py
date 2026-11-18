"""Shared ASCII patterns and calendar/time validation."""

import re
from datetime import date, datetime, timedelta, timezone


EMPLOYEE_ID = re.compile(r"E[0-9]{3}")
CLAIM_ID = re.compile(r"C[0-9]{4}")
CURRENCY = re.compile(r"[A-Z]{3}")
AMOUNT = re.compile(r"[0-9]+(?:\.[0-9]{1,2})?")
RATE_VALUE = re.compile(r"[0-9]+(?:\.[0-9]{1,6})?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIMESTAMP = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})"
    r"(Z|[+-][0-9]{2}:[0-9]{2})")


def parse_date(value):
    if not _DATE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def parse_timestamp(value):
    match = _TIMESTAMP.fullmatch(value)
    if not match:
        return None
    offset = match[7]
    minutes = 0
    if offset != "Z":
        hours, remainder = int(offset[1:3]), int(offset[4:6])
        if remainder > 59 or hours * 60 + remainder > 14 * 60:
            return None
        minutes = (hours * 60 + remainder) * (-1 if offset[0] == "-" else 1)
    try:
        stamp = datetime(*(int(match[i]) for i in range(1, 7)),
                         tzinfo=timezone(timedelta(minutes=minutes)))
        return stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None
