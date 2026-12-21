"""A person's local dates: parsing them, and the local day a stored UTC timestamp falls on."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class LocalDateError(ValueError):
    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def parse_date(value: Any) -> date:
    if not (isinstance(value, str) and _DATE_RE.fullmatch(value)):
        raise LocalDateError("invalid_date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise LocalDateError("invalid_date") from None


def local_date(timestamp: str, offset_minutes: int) -> date | None:
    try:
        ts = datetime.fromisoformat(timestamp)
    except (TypeError, ValueError):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (ts.astimezone(timezone.utc) + timedelta(minutes=offset_minutes)).date()


def tz_offset(value: Any) -> int:
    if value is None:
        return 0
    if not (isinstance(value, int) and not isinstance(value, bool) and -840 <= value <= 840):
        raise LocalDateError("invalid_tz_offset")
    return value
