"""Trusted UTC clock primitives and deterministic elapsed-time helpers."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol


def parse_utc(timestamp: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp into a timezone-aware UTC datetime."""
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise ValueError("Timestamp must be a non-empty ISO-8601 UTC string")
    raw = timestamp.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        raise ValueError("Timestamp must include explicit UTC timezone offset")
    return dt.astimezone(UTC)


def format_utc(dt: datetime) -> str:
    """Format a datetime as canonical second-precision ISO-8601 UTC with Z suffix."""
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def elapsed_seconds(earlier_utc: str, later_utc: str) -> int:
    """Return non-negative whole seconds elapsed between two trusted UTC timestamps."""
    delta = int((parse_utc(later_utc) - parse_utc(earlier_utc)).total_seconds())
    return max(0, delta)


class TrustedClock(Protocol):
    """Protocol for trusted UTC time authorities."""

    def now_utc(self) -> str:
        ...


class SystemUTCClock:
    """Production system UTC clock."""

    def now_utc(self) -> str:
        return format_utc(datetime.now(UTC))


class StepClock:
    """Deterministic controllable UTC clock for offline tests and replay verification."""

    def __init__(self, start_utc: str = "2026-11-26T10:00:00Z"):
        self._current = parse_utc(start_utc)

    def now_utc(self) -> str:
        return format_utc(self._current)

    def advance(self, seconds: int = 0, *, minutes: int = 0, hours: int = 0, days: int = 0) -> str:
        delta = timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)
        if delta.total_seconds() < 0:
            raise ValueError("Trusted clock cannot move backward")
        self._current = self._current + delta
        return self.now_utc()

    def set_utc(self, timestamp: str) -> str:
        self._current = parse_utc(timestamp)
        return self.now_utc()
