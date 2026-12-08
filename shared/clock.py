"""Riyadh time. Saudi Arabia is UTC+3 all year with no daylight saving, so a fixed offset is exact and needs
no tz database (Windows Python ships without one)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

RIYADH = timezone(timedelta(hours=3), "Asia/Riyadh")


def now() -> datetime:
    return datetime.now(RIYADH)


def stamp() -> str:
    return now().isoformat(timespec="seconds")
