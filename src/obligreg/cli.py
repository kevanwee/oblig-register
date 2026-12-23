"""CLI: validate, schema, resolve, render, ics, upcoming."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from . import __version__
from .ics import to_ics
from .models import json_schema, load_register
from .render import render_markdown, upcoming
from .resolve import resolve, term_warning


def _load(path: Path):
    try:
        return load_register(path)
    except ValidationError as e:
        print(f"invalid register {path}:\n{e}", file=sys.stderr)
        sys.exit(2)


def _resolve(a, reg):
    """Resolve with the jurisdiction's holidays, downloading published years that are missing.

    Dates that still cannot be worked out stay in the result with a reason."""
    if not a.jurisdiction:
        return resolve(reg, horizon=a.horizon, allow_gaps=True)
    try:
        from sg_deadline import load_calendar
        from sg_deadline.calendar_store import CalendarStore
        from sg_deadline.preparation import prepare
    except ImportError:
        print("warning: --jurisdiction needs sg-deadline 0.2+; "
              "business-day obligations will be unresolved", file=sys.stderr)
        return resolve(reg, horizon=a.horizon, allow_gaps=True)
    if a.jurisdiction.upper() != "SG":  # only Singapore has a download
        return resolve(reg, load_calendar(a.jurisdiction), horizon=a.horizon, allow_gaps=True)
    store = CalendarStore()
    try:
        done = prepare(lambda cal: resolve(reg, cal, horizon=a.horizon), store=store,
                       offline=a.offline)
    except LookupError as exc:  # a year is still missing: keep the dates that are known
        print(f"warning: {exc}", file=sys.stderr)
        return resolve(reg, store.calendar()[0], horizon=a.horizon, allow_gaps=True)
    for warning in done.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return done.value


def _report_missing(res):
    for r in res:
        if r.unresolved_reason:
            print(f"not in this output: {r.obligation.id}: {r.unresolved_reason}",
                  file=sys.stderr)


def cmd_validate(a):
    for p in a.register:
        r = _load(p)
        print(f"ok  {p}  ({r.contract}, {len(r.obligations)} obligations)")
        if warning := term_warning(r):
            print(f"check  {warning}")
    return 0


def cmd_schema(a):
    print(json.dumps(json_schema(), indent=2))
    return 0


def cmd_resolve(a):
    reg = _load(a.register)
    res = _resolve(a, reg)
    for r in res:
        print("\n".join(r.trace))
        rc = r.obligation.trigger.recurrence
        if rc and rc.business_day_of_month and r.occurrences:
            print("  => " + ", ".join(str(d) for d in r.occurrences))
        elif r.resolved:
            print(f"  => {r.deadline}")
        if r.unresolved_reason:
            print(f"  => {'INCOMPLETE' if r.resolved else 'UNRESOLVED'}: {r.unresolved_reason}")
        print()
    n = sum(1 for r in res if r.unresolved_reason)
    return 1 if (n and a.strict) else 0


def cmd_render(a):
    reg = _load(a.register)
    print(render_markdown(_resolve(a, reg), reg))
    return 0


def cmd_ics(a):
    reg = _load(a.register)
    res = _resolve(a, reg)
    ics = to_ics(res, reg)
    _report_missing(res)
    if a.output:
        a.output.write_text(ics, encoding="utf-8", newline="")
        print(f"wrote {a.output}")
    else:
        sys.stdout.write(ics)
    return 0


def cmd_upcoming(a):
    reg = _load(a.register)
    res = _resolve(a, reg)
    _report_missing(res)
    for d, r in upcoming(res, as_of=a.as_of, days=a.days):
        o = r.obligation
        print(f"{d}  {o.obligor:20} {o.description}  (cl {o.clause_ref})")
    return 0


def cmd_amend_example(a):
    from .amendment_example import create

    if a.out.exists():
        raise ValueError(f"{a.out} already exists; choose a new folder")
    create(a.out, a.scenario)
    print(f"Wrote a synthetic {a.scenario} amendment set to {a.out}")
    return 0


def cmd_amend_build(a):
    from .amendment_package import build, inputs
    from .amendments import analyze

    snapshot = None
    if a.jurisdiction:
        if a.jurisdiction != "SG":
            raise ValueError("Automatic calendar preparation currently supports SG only")
        try:
            from sg_deadline.calendar_store import CalendarStore
            from sg_deadline.preparation import prepare
        except ImportError as exc:
            raise ValueError("Install sg-deadline 0.2+ for official calendar preparation") from exc
        base, plan, documents, hashes = inputs(a.base, a.plan)
        try:
            prepared = prepare(
                lambda cal: analyze(base, plan, documents, cal, horizon=a.horizon),
                store=CalendarStore(a.calendar_cache) if a.calendar_cache else CalendarStore(),
                offline=a.offline, identity=hashes)
        except LookupError as exc:
            raise ValueError(f"Calendar preparation failed: {exc}. "
                             "No review was published.") from exc
        snapshot = {"jurisdiction": "SG", "weekend": list(prepared.calendar.weekend),
                    "years": prepared.receipt["calendars"], "warnings": prepared.warnings}
    package = build(a.base, a.plan, a.out, calendar=snapshot, horizon=a.horizon)
    print(f"Review {package['digest']}\nOpen {a.out / 'review.html'}")
    print(f"{len(package['payload']['analysis']['blockers'])} approval blocker(s)")
    return 0


def cmd_amend_apply(a):
    from .amendment_package import apply

    outcome = apply(a.review, a.base, a.plan, a.decision, a.out)
    print(f"Recorded {outcome}: {a.out}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="obligreg", description="Contract obligations as data.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--jurisdiction", "-j", help="e.g. SG; enables business-day arithmetic")
    p.add_argument("--horizon", type=date.fromisoformat,
                   help="end date for open-ended recurrences (default: register expiry)")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate")
    v.add_argument("register", type=Path, nargs="+")
    v.set_defaults(fn=cmd_validate)

    s = sub.add_parser("schema")
    s.set_defaults(fn=cmd_schema)

    r = sub.add_parser("resolve", help="print every deadline with its trace")
    r.add_argument("register", type=Path)
    r.add_argument("--strict", action="store_true", help="exit 1 if anything is unresolved")
    r.set_defaults(fn=cmd_resolve)

    m = sub.add_parser("render", help="markdown register")
    m.add_argument("register", type=Path)
    m.set_defaults(fn=cmd_render)

    i = sub.add_parser("ics", help="calendar export")
    i.add_argument("register", type=Path)
    i.add_argument("-o", "--output", type=Path)
    i.set_defaults(fn=cmd_ics)

    u = sub.add_parser("upcoming")
    u.add_argument("register", type=Path)
    u.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    u.add_argument("--days", type=int, default=90)
    u.set_defaults(fn=cmd_upcoming)

    for command in (r, m, i, u):
        command.add_argument("--offline", action="store_true",
                             help="do not download public holidays; use saved ones only")

    amend = sub.add_parser("amend", help="source-backed amendment impact review")
    actions = amend.add_subparsers(dest="action", required=True)
    example = actions.add_parser("example", help="write a synthetic set to practise on")
    example.add_argument("--out", type=Path, required=True)
    example.add_argument("--scenario", default="renewal",
                         choices=["renewal", "business-day", "ambiguous"])
    example.set_defaults(fn=cmd_amend_example)
    build = actions.add_parser("build", help="freeze inputs and create a local review")
    build.add_argument("--base", type=Path, required=True)
    build.add_argument("--plan", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--calendar-cache", type=Path)
    build.add_argument("--offline", action="store_true")
    build.set_defaults(fn=cmd_amend_build)
    apply = actions.add_parser("apply", help="validate the decision and publish a new version")
    apply.add_argument("--base", type=Path, required=True)
    apply.add_argument("--plan", type=Path, required=True)
    apply.add_argument("--review", type=Path, required=True)
    apply.add_argument("--decision", type=Path, required=True)
    apply.add_argument("--out", type=Path, required=True)
    apply.set_defaults(fn=cmd_amend_apply)

    a = p.parse_args(argv)
    # Windows consoles and redirected files default to a legacy code page.
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        return a.fn(a)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
