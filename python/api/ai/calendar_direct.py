"""Direct path for "what's on my calendar <day>" in live chat.

The generic CALENDAR_LIST micro-loop costs three model round trips:
classify, pick the tool + date window, then phrase the answer. For the
most common live question — the speaker asking about their own
calendar for one unambiguous day or range — the intent and window can
be worked out in code, so only the final phrasing call remains.

Deliberately narrow. Anything that isn't clearly "read my own calendar
for <today | tonight | tomorrow | weekday | this week | this weekend>"
returns ``None`` and the regular triage flow runs: other people's
calendars, free/busy questions, "next <weekday>" (ambiguous), explicit
dates, writes, or compound asks.

The calendar read goes through the normal ``calendar_list_for_person``
tool, so the authz detail gate and Google error handling are unchanged.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta
from typing import Optional

from ..config import get_settings
from ..db import SessionLocal
from . import llm
from . import tools as agent_tools
from .llm_types import LLMError
from .time_context import family_timezone, week_start

logger = logging.getLogger(__name__)

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_WEEKDAY_ALIASES = {
    "mon": 0, "tue": 1, "tues": 1, "wed": 2, "weds": 2, "thu": 3, "thur": 3,
    "thurs": 3, "fri": 4, "sat": 5, "sun": 6,
    **{name: i for i, name in enumerate(_WEEKDAYS)},
}

_CALENDAR_WORDS = re.compile(r"\b(calendar|schedule|agenda)\b")
_SELF_WORDS = re.compile(r"\b(my|i|me)\b")
_READ_WORDS = re.compile(
    r"\b(what|what's|whats|how|look|looks|looking|show|anything|tell me|read|going on)\b"
)
# Anything that means a write, a different question type, or another
# subject sends the turn back to the regular flow.
_REJECT_WORDS = re.compile(
    r"\b(add|book|put|move|cancel|delete|remove|create|remind|invite|reschedule|"
    r"free|available|availability|busy|open slot|slots?|when|email|text|send|"
    r"and|or|with|our|his|her|their|family|everyone|next|last|after|before|"
    r"until|through|between|month|year)\b"
)
_DATE_LIKE = re.compile(
    r"\b(\d{1,2}/\d{1,2}|jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|"
    r"january|february|march|april|june|july|august|september|october|"
    r"november|december|\d{1,2}(st|nd|rd|th))\b"
)


@dataclass(frozen=True)
class DayWindow:
    start: date
    end: date  # exclusive
    label: str


def parse_self_calendar_read(
    text: str, *, today: date, week_starts_on: Optional[str] = None
) -> Optional[DayWindow]:
    """Return the date window for an unambiguous own-calendar read, else ``None``."""
    low = re.sub(r"[^\w\s'/]", " ", (text or "").lower())
    low = re.sub(r"\s+", " ", low).strip()
    if not low or len(low) > 120:
        return None
    if not (_CALENDAR_WORDS.search(low) and _SELF_WORDS.search(low) and _READ_WORDS.search(low)):
        return None
    if _REJECT_WORDS.search(low) or _DATE_LIKE.search(low):
        return None

    one_day = timedelta(days=1)
    if re.search(r"\bthis weekend\b", low):
        saturday = today + timedelta(days=(5 - today.weekday()) % 7)
        if today.weekday() == 6:
            saturday = today - one_day
        start = max(saturday, today)
        return DayWindow(start, saturday + timedelta(days=2), "this weekend")

    weekday_hits = [
        _WEEKDAY_ALIASES[w] for w in re.findall(r"\b[a-z]+\b", low) if w in _WEEKDAY_ALIASES
    ]
    day_words = [w for w in ("today", "tonight", "tomorrow") if re.search(rf"\b{w}\b", low)]
    this_week = bool(re.search(r"\bthis week\b", low))

    if len(weekday_hits) + len(day_words) > 1:
        return None
    if day_words:
        if this_week:
            return None
        d = today + one_day if day_words[0] == "tomorrow" else today
        return DayWindow(d, d + one_day, day_words[0])
    if weekday_hits:
        target = weekday_hits[0]
        delta = (target - today.weekday()) % 7
        d = today + timedelta(days=delta)
        explicit_this = this_week or re.search(rf"\bthis {_WEEKDAYS[target]}\b", low)
        if explicit_this and d >= week_start(today, starts_on=week_starts_on) + timedelta(days=7):
            # "Wednesday this week" when this week's Wednesday is past.
            return None
        return DayWindow(d, d + one_day, _WEEKDAYS[target].capitalize())
    if this_week:
        ws = week_start(today, starts_on=week_starts_on)
        return DayWindow(today, ws + timedelta(days=7), "this week")
    return None


_PHRASE_INSTRUCTIONS = (
    "Answer the user's question using ONLY the calendar data below "
    "(the result of calendar_list_for_person for {label}, "
    "{start} to {end_inclusive}). If there are no events, say the day "
    "is clear. If the data reports an error or a calendar that isn't "
    "shared, say so plainly. Do not mention tools or JSON."
)


async def try_answer(
    text: str,
    *,
    family_id: int,
    person_id: Optional[int],
    assistant_id: Optional[int],
    requestor_is_admin: bool,
    reply_channel: str,
    system_prompt_builder,
) -> Optional[str]:
    """Answer an own-calendar read directly, or ``None`` to fall through.

    ``system_prompt_builder(db) -> str`` supplies the same slim prompt the
    CALENDAR_LIST micro-loop uses, so persona and speaker scope match.
    """
    settings = get_settings()
    if not settings.AI_CALENDAR_DIRECT_ENABLED or person_id is None or assistant_id is None:
        return None

    started = time.monotonic()
    with SessionLocal() as db:
        tz = family_timezone(db, family_id)
        window = parse_self_calendar_read(
            text, today=datetime.now(tz).date(), week_starts_on=settings.WEEK_STARTS_ON
        )
        if window is None:
            return None

        registry = agent_tools.build_default_registry()
        if "google" not in agent_tools.detect_capabilities(db, assistant_id):
            return None
        args = {
            "window_start": datetime.combine(window.start, dtime.min, tz).isoformat(),
            "window_end": datetime.combine(window.end, dtime.min, tz).isoformat(),
        }
        ctx = agent_tools.ToolContext(
            db=db,
            family_id=family_id,
            assistant_id=assistant_id,
            person_id=person_id,
            is_admin=requestor_is_admin,
            inbound_attachments=[],
            reply_channel=reply_channel,
            reply_is_shared=False,
        )
        result = await registry.execute("calendar_list_for_person", args, ctx)
        if not result.ok:
            logger.info(
                "[calendar_direct] tool error %s — falling through", (result.error or "")[:120]
            )
            return None
        system = system_prompt_builder(db)

    tool_ms = int((time.monotonic() - started) * 1000)
    instructions = _PHRASE_INSTRUCTIONS.format(
        label=window.label,
        start=window.start.isoformat(),
        end_inclusive=(window.end - timedelta(days=1)).isoformat(),
    )
    payload = json.dumps(result.to_payload(), default=str, ensure_ascii=False)
    try:
        reply = await asyncio.wait_for(
            llm.chat_oneshot(
                system=system,
                user=f"{text}\n\n--- {instructions}\n{payload}",
                temperature=0.2,
                max_tokens=400,
                timeout_s=settings.AI_FAST_ACTION_TURN_TIMEOUT_S,
            ),
            timeout=settings.AI_FAST_ACTION_TURN_TIMEOUT_S,
        )
    except (asyncio.TimeoutError, LLMError) as exc:
        logger.info("[calendar_direct] phrasing failed (%s) — falling through", exc)
        return None

    reply = (reply or "").strip()
    logger.info(
        "[calendar_direct] done window=%s..%s label=%s tool_ms=%d total_ms=%d reply_chars=%d",
        window.start,
        window.end,
        window.label,
        tool_ms,
        int((time.monotonic() - started) * 1000),
        len(reply),
    )
    return reply or None


__all__ = ["DayWindow", "parse_self_calendar_read", "try_answer"]
