"""Parser tests for the live-chat direct calendar path (no DB, no network)."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))

from api.ai.calendar_direct import parse_self_calendar_read  # noqa: E402

MONDAY = date(2026, 12, 14)
THURSDAY = date(2026, 12, 17)
SUNDAY = date(2026, 12, 20)


def _window(text: str, today: date = MONDAY):
    w = parse_self_calendar_read(text, today=today, week_starts_on="sunday")
    return (w.start, w.end) if w else None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("hi Avi what is my calendar look like for Wednesday this week",
         (date(2026, 12, 16), date(2026, 12, 17))),
        ("What's on my calendar today?", (MONDAY, date(2026, 12, 15))),
        ("what does my schedule look like tomorrow", (date(2026, 12, 15), date(2026, 12, 16))),
        ("Avi, anything on my calendar tonight?", (MONDAY, date(2026, 12, 15))),
        ("what's on my calendar this wed", (date(2026, 12, 16), date(2026, 12, 17))),
        ("whats on my calendar friday", (date(2026, 12, 18), date(2026, 12, 19))),
        ("how does my calendar look this week", (MONDAY, date(2026, 12, 20))),
        ("what's on my calendar this weekend", (date(2026, 12, 19), date(2026, 12, 21))),
        # Bare weekday already past this week -> the upcoming one.
        ("what's on my calendar wednesday", (date(2026, 12, 23), date(2026, 12, 24))),
    ],
)
def test_parses_own_calendar_reads(text, expected):
    today = THURSDAY if text == "what's on my calendar wednesday" else MONDAY
    assert _window(text, today) == expected


def test_this_weekend_on_sunday_starts_today():
    assert _window("what's on my calendar this weekend", SUNDAY) == (SUNDAY, date(2026, 12, 21))


@pytest.mark.parametrize(
    "text, today",
    [
        ("what's on Emma's calendar tomorrow", MONDAY),           # no self word
        ("what's on my calendar next wednesday", MONDAY),         # ambiguous "next"
        ("add dentist to my calendar tomorrow at 3", MONDAY),     # write
        ("am I free on my calendar friday", MONDAY),              # availability
        ("what's on my calendar Dec 18", MONDAY),                 # explicit date
        ("what's on my and Emma's calendar today", MONDAY),       # compound
        ("what's on my calendar tuesday and wednesday", MONDAY),  # two days
        ("what's on my calendar", MONDAY),                        # no day
        ("what's on my calendar this week wednesday", THURSDAY),  # this week's Wed is past
        ("what's the weather today", MONDAY),                     # not calendar
    ],
)
def test_falls_through(text, today):
    assert _window(text, today) is None
