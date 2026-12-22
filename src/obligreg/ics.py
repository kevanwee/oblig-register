"""RFC 5545 export. Hand-rolled on purpose: the subset we need is small and a dependency
would be larger than this file."""

from __future__ import annotations

import re
from datetime import date, timedelta

from .models import Freq, Register
from .resolve import Resolved

_RRULE = {Freq.WEEKLY: "FREQ=WEEKLY", Freq.MONTHLY: "FREQ=MONTHLY",
          Freq.QUARTERLY: "FREQ=MONTHLY;INTERVAL=3", Freq.ANNUAL: "FREQ=YEARLY"}


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Fold at 75 octets per RFC 5545 s 3.1."""
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > 75:
            out.append(cur)
            cur = " " + ch
        else:
            cur += ch
    out.append(cur)
    return "\r\n".join(out)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _d(d: date) -> str:
    return d.strftime("%Y%m%d")


def to_ics(resolved: list[Resolved], reg: Register, *,
           prodid: str = "-//oblig-register//EN") -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{prodid}", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{_esc(reg.contract)} obligations"]
    for r in resolved:
        if not r.resolved:
            continue
        o = r.obligation
        desc = (f"Clause {o.clause_ref}\n\"{o.verbatim}\"\n\nObligor: {o.obligor}\n"
                f"Obligee: {o.obligee}")
        if o.condition:
            desc += f"\nCondition: {o.condition}"
        if o.consequence:
            desc += f"\nConsequence: {o.consequence}"
        desc += "\n\n" + "\n".join(r.trace)
        for start, uid in calendar_events(r, reg):
            lines += _event(r, reg, desc, start, uid)
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def calendar_events(r: Resolved, reg: Register) -> list[tuple[date, str]]:
    """The (start date, UID) of each calendar event for a resolved obligation."""
    uid = f"{_slug(reg.contract)}-{r.obligation.id}"
    rc = r.obligation.trigger.recurrence
    if rc and rc.business_day_of_month:  # no RRULE can follow public holidays
        return [(d, f"{uid}-{d:%Y%m}@oblig-register") for d in r.occurrences]
    return [(r.occurrences[0] if r.occurrences else r.deadline, f"{uid}@oblig-register")]


def _event(r: Resolved, reg: Register, desc: str, start: date, uid: str) -> list[str]:
    o = r.obligation
    ev = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{_d(date.today())}T000000Z",
        f"DTSTART;VALUE=DATE:{_d(start)}",
        f"DTEND;VALUE=DATE:{_d(start + timedelta(days=1))}",
        f"SUMMARY:{_esc(f'[{reg.contract}] {o.description}')}",
        f"DESCRIPTION:{_esc(desc)}",
        f"CATEGORIES:{o.category.value.upper()}",
    ]
    rc = o.trigger.recurrence
    if rc and r.occurrences and not rc.business_day_of_month:
        ev.append(f"RRULE:{_RRULE[rc.freq]};UNTIL={_d(r.occurrences[-1])}")
    if o.lead_days:
        ev += ["BEGIN:VALARM", "ACTION:DISPLAY",
               f"DESCRIPTION:{_esc(o.description)}",
               f"TRIGGER:-P{o.lead_days}D", "END:VALARM"]
    ev.append("END:VEVENT")
    return ev
