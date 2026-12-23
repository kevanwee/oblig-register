import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from obligreg import Register, load_register, render_markdown, resolve, to_ics, upcoming
from obligreg.cli import main
from obligreg.models import json_schema

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample-register.yaml"


class WeekdayCalendar:
    """Minimal working-day calendar (weekends only) so tests do not need sg-deadline."""

    def add_working_days(self, d: date, n: int) -> date:
        step = 1 if n >= 0 else -1
        left = abs(n)
        while left:
            d += timedelta(days=step)
            if d.weekday() < 5:
                left -= 1
        return d


@pytest.fixture
def reg():
    return load_register(SAMPLE)


def test_sample_validates(reg):
    assert len(reg.obligations) == 8
    assert reg.notice_clause and len(reg.notice_clause.methods) == 3


def test_schema_file_matches_model():
    committed = json.loads((ROOT / "schema" / "register.schema.json").read_text("utf-8"))
    assert committed == json_schema(), "run: obligreg schema > schema/register.schema.json"


def test_validation_errors(reg):
    raw = reg.model_dump(mode="json")
    raw["obligations"][0]["obligor"] = "Nobody"
    with pytest.raises(ValidationError, match="not a party"):
        Register.model_validate(raw)

    raw = reg.model_dump(mode="json")
    raw["obligations"][5]["trigger"]["relative"]["anchor"] = "no-such-id"
    with pytest.raises(ValidationError, match="not an obligation id"):
        Register.model_validate(raw)

    raw = reg.model_dump(mode="json")
    raw["obligations"][0]["verbatim"] = "short"
    with pytest.raises(ValidationError):
        Register.model_validate(raw)

    raw = reg.model_dump(mode="json")
    raw["obligations"][2]["trigger"]["relative"]["days"] = 3  # now both days and business_days
    with pytest.raises(ValidationError, match="exactly one"):
        Register.model_validate(raw)


def test_resolve_dates(reg):
    res = {r.obligation.id: r for r in resolve(reg, WeekdayCalendar())}
    # 90 days before 2029-02-28 = 2028-11-30
    assert res["non-renewal-notice"].deadline == date(2028, 11, 30)
    assert res["price-review"].deadline == date(2028, 10, 31)
    # 14 weekdays after Sun 2026-03-01 -> Mon 2 Mar is day 1 ... Thu 19 Mar is day 14
    assert res["insurance-certificate"].deadline == date(2026, 3, 19)
    # annual recurrence: 2026, 2027, 2028 (2029-03-01 is past expiry)
    assert res["annual-fee"].occurrences == [date(2026, 3, 1), date(2027, 3, 1), date(2028, 3, 1)]
    # 5th weekday after the end of March 2026: 1 2 3 6 7 April; one report per month of the term
    assert res["sla-report"].occurrences[0] == date(2026, 4, 7)
    assert len(res["sla-report"].occurrences) == 36
    # event-anchored chain: unresolved until the event is dated
    assert not res["data-return"].resolved
    assert "termination" in res["data-return"].unresolved_reason
    assert not res["data-deletion"].resolved
    assert not res["breach-notification"].resolved


def test_event_dated_resolves_chain(reg):
    reg.events["termination"] = date(2027, 6, 30)
    res = {r.obligation.id: r for r in resolve(reg, WeekdayCalendar())}
    assert res["data-return"].deadline == date(2027, 7, 30)
    assert res["data-deletion"].deadline == date(2027, 8, 29)
    assert any("deadline of data-return" in line for line in res["data-deletion"].trace)


def test_business_days_without_calendar_is_unresolved(reg):
    res = {r.obligation.id: r for r in resolve(reg, None)}
    assert not res["insurance-certificate"].resolved
    assert "calendar" in res["insurance-certificate"].unresolved_reason


def test_ics_output(reg):
    ics = to_ics(resolve(reg, WeekdayCalendar()), reg)
    assert ics.startswith("BEGIN:VCALENDAR\r\n")
    assert "RRULE:FREQ=YEARLY;UNTIL=20280301" in ics
    assert "sla-report-202604@oblig-register" in ics
    assert "TRIGGER:-P45D" in ics  # non-renewal lead time
    assert "UID:acme-beta-msa-2026-annual-fee@oblig-register" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert "data-return" not in ics  # unresolved obligations are not exported


def test_render_and_upcoming(reg):
    res = resolve(reg, WeekdayCalendar())
    md = render_markdown(res, reg)
    assert "## Not yet dated" in md and "## Notices (clause 21)" in md
    assert "| email | +1 business day(s), cutoff 17:00 |" in md
    up = upcoming(res, as_of=date(2028, 10, 1), days=90)
    ids = [r.obligation.id for _, r in up]
    assert ids[:2] == ["sla-report", "sla-report"] or "price-review" in ids
    assert "price-review" in ids and "non-renewal-notice" in ids


def test_cli(capsys):
    assert main(["validate", str(SAMPLE)]) == 0
    assert main(["resolve", str(SAMPLE), "--strict"]) == 1  # event-anchored items unresolved
    assert main(["render", str(SAMPLE)]) == 0
    assert main(["ics", str(SAMPLE)]) == 0
    assert "BEGIN:VEVENT" in capsys.readouterr().out


def test_with_sg_deadline_calendar(reg):
    sg = pytest.importorskip("sg_deadline", reason="optional integration with sg-deadline")
    cal = sg.load_calendar("SG")
    res = {r.obligation.id: r for r in resolve(reg, cal, allow_gaps=True)}
    # Good Friday is 3 April 2026, so the 5th business day moves from 7 to 8 April
    assert res["sla-report"].occurrences[0] == date(2026, 4, 8)
    # 14 SG working days after Sun 1 Mar 2026: no public holidays in that window -> 19 Mar
    assert res["insurance-certificate"].deadline == date(2026, 3, 19)


# -- "within N Business Days after the end of each month" --------------------------------


def _with(reg, **recurrence):
    raw = reg.model_dump(mode="json")
    raw["obligations"][1]["trigger"]["recurrence"] = recurrence
    return Register.model_validate(raw)


def test_nth_business_day_of_each_month(reg):
    r = _with(reg, freq="monthly", business_day_of_month=5, start="2026-10-01",
              until="2027-02-28")
    got = {x.obligation.id: x for x in resolve(r, WeekdayCalendar())}["sla-report"]
    # Counting weekdays from the 1st of each month (weekends only, no holidays):
    # Oct 2026 starts Thu: 1 2 5 6 7. Nov starts Sun: 2 3 4 5 6. Dec starts Tue: 1 2 3 4 7.
    # Jan 2027 starts Fri: 1 4 5 6 7. Feb starts Mon: 1 2 3 4 5.
    assert got.occurrences == [date(2026, 10, 7), date(2026, 11, 6), date(2026, 12, 7),
                               date(2027, 1, 7), date(2027, 2, 5)]
    assert got.deadline == date(2026, 10, 7)


def test_nth_business_day_without_calendar_is_unresolved(reg):
    r = _with(reg, freq="monthly", business_day_of_month=5)
    got = {x.obligation.id: x for x in resolve(r, None)}["sla-report"]
    assert not got.resolved and "calendar" in got.unresolved_reason


def test_nth_business_day_shows_where_the_calendar_runs_out(reg):
    class To2026(WeekdayCalendar):
        def add_working_days(self, d, n):
            if d.year > 2026 or (d.month, d.day) == (12, 31):
                raise LookupError("no holiday data for 2027")
            return super().add_working_days(d, n)

    r = _with(reg, freq="monthly", business_day_of_month=5, start="2026-11-01",
              until="2027-02-28")
    with pytest.raises(LookupError):  # callers that can fetch the missing year rely on this
        resolve(r, To2026())
    res = resolve(r, To2026(), allow_gaps=True)
    got = {x.obligation.id: x for x in res}["sla-report"]
    assert got.occurrences == [date(2026, 11, 6), date(2026, 12, 7)]
    assert "2027-01" in got.unresolved_reason and "no holiday data" in got.unresolved_reason
    assert "2027-01" in render_markdown(res, r).split("## Not yet dated")[1]


def test_nth_business_day_is_exported_as_separate_dated_events(reg):
    r = _with(reg, freq="monthly", business_day_of_month=5, start="2026-10-01",
              until="2026-11-30")
    ics = to_ics([x for x in resolve(r, WeekdayCalendar()) if x.obligation.id == "sla-report"], r)
    assert "RRULE" not in ics  # no rule can follow public holidays
    assert "DTSTART;VALUE=DATE:20261007" in ics and "DTSTART;VALUE=DATE:20261106" in ics
    assert "UID:acme-beta-msa-2026-sla-report-202610@oblig-register" in ics
    assert ics.count("BEGIN:VEVENT") == 2 == ics.count("BEGIN:VALARM")


@pytest.mark.parametrize("bad", [
    {"freq": "weekly", "business_day_of_month": 5},
    {"freq": "monthly", "business_day_of_month": 5, "day_of_month": 7},
])
def test_nth_business_day_shape(reg, bad):
    with pytest.raises(ValidationError):
        _with(reg, **bad)


# -- a term that may end a day earlier than recorded -------------------------------------


@pytest.mark.parametrize("effective, expiry, warned", [
    ("2026-10-01", "2028-10-01", True),   # 24 months, recorded on the anniversary
    ("2026-10-01", "2028-09-30", False),  # last day of a term that includes 1 October 2026
    ("2026-10-15", "2028-12-31", False),
])
def test_expiry_on_the_anniversary_is_flagged(reg, effective, expiry, warned, tmp_path, capsys):
    raw = reg.model_dump(mode="json")
    raw.update(effective_date=effective, expiry=expiry)
    r = Register.model_validate(raw)
    assert ("a day late" in render_markdown(resolve(r, WeekdayCalendar()), r)) is warned
    path = tmp_path / "r.yaml"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert main(["validate", str(path)]) == 0
    assert ("2028-09-30" in capsys.readouterr().out) is warned


# -- no agreement text ships for an assistant to mistake for the user's contract ---------


def test_no_agreement_file_ships_and_the_example_can_be_generated(tmp_path, capsys):
    assert not [p for p in (ROOT / "examples").rglob("*") if p.suffix in (".txt", ".md", ".docx")]
    assert main(["amend", "example", "--out", str(tmp_path / "ex")]) == 0
    assert main(["amend", "build", "--base", str(tmp_path / "ex/base.yaml"), "--plan",
                 str(tmp_path / "ex/proposal.json"), "--out", str(tmp_path / "review")]) == 0
    assert (tmp_path / "review/review.html").is_file()
    capsys.readouterr()


def test_last_day_to_act_on_a_weekend_is_flagged(reg):
    # 30 Sep 2028 less 90 days is 2 Jul 2028, a Sunday: an email sent then is received on Monday.
    raw = reg.model_dump(mode="json")
    raw.update(effective_date="2026-10-01", expiry="2028-09-30")
    res = resolve(Register.model_validate(raw), WeekdayCalendar())
    got = {x.obligation.id: x for x in res}["non-renewal-notice"]
    assert got.deadline == date(2028, 7, 2)
    assert any("Sunday" in t and "2028-06-30" in t for t in got.trace)
    assert "2028-07-02 (Sunday, so act by 2028-06-30)" in render_markdown(res, reg)


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0 and "obligreg" in capsys.readouterr().out


# -- the everyday commands use the holidays sg-deadline can download -----------------------

HOLIDAYS_2027 = [{"date": "2027-01-01", "name": "New Year's Day"},
                 {"date": "2027-02-06", "name": "Chinese New Year"},
                 {"date": "2027-02-07", "name": "Chinese New Year"},
                 {"date": "2027-02-08", "name": "Chinese New Year (observed)"}]


@pytest.fixture
def store(monkeypatch, tmp_path):
    """sg-deadline with an empty cache and a stand-in for the download. No network."""
    pytest.importorskip("sg_deadline.calendar_store", reason="optional integration")
    from sg_deadline.calendar_store import CalendarStore

    monkeypatch.setenv("SG_DEADLINE_CACHE", str(tmp_path / "cache"))
    state = {"calls": 0, "error": None}

    def refresh(self, year=None, *, force=False):
        state["calls"] += 1
        if not state["error"]:
            self.publish({"jurisdiction": "SG", "year": 2027, "holidays": HOLIDAYS_2027,
                          "source": "test", "retrieved": "2026-12-23", "verified": False},
                         {"kind": "official-download", "retrieved_at": self.now().isoformat()})
        return {"error": state["error"]}

    monkeypatch.setattr(CalendarStore, "refresh", refresh)
    return state


def _file(reg, tmp_path, until):
    r = _with(reg, freq="monthly", business_day_of_month=5, start="2026-12-01", until=until)
    path = tmp_path / "register.yaml"
    path.write_text(json.dumps(r.model_dump(mode="json")), encoding="utf-8")
    return str(path)


def test_commands_download_a_missing_year(reg, store, tmp_path, capsys):
    path = _file(reg, tmp_path, "2027-02-28")
    # Jan 2027: Fri 1 is New Year's Day, so 4 5 6 7 8. Feb: 1 2 3 4 5, before Chinese New Year.
    assert main(["-j", "SG", "resolve", path]) == 0
    out = capsys.readouterr().out
    assert "2026-12-07, 2027-01-08, 2027-02-05" in out and "INCOMPLETE" not in out
    assert store["calls"] == 1
    assert main(["-j", "sg", "ics", path]) == 0
    assert "DTSTART;VALUE=DATE:20270108" in capsys.readouterr().out
    assert main(["-j", "SG", "upcoming", path, "--as-of", "2027-01-01", "--days", "31"]) == 0
    assert "2027-01-08" in capsys.readouterr().out
    assert main(["-j", "SG", "render", path]) == 0
    assert "business day 5, 3x" in capsys.readouterr().out


def test_an_unpublished_year_still_leaves_the_known_dates(reg, store, tmp_path, capsys):
    path = _file(reg, tmp_path, "2028-01-31")
    assert main(["-j", "SG", "resolve", path]) == 0
    out = capsys.readouterr().out
    assert "2027-01-08" in out and "2027-12-07" in out
    assert "INCOMPLETE: dates from 2028-01" in out


@pytest.mark.parametrize("offline", [True, False])
def test_no_download_gives_the_bundled_years_and_says_why(reg, store, tmp_path, capsys, offline):
    store["error"] = "no connection"
    path = _file(reg, tmp_path, "2027-02-28")
    assert main(["-j", "SG", "resolve", path, *(["--offline"] if offline else [])]) == 0
    got = capsys.readouterr()
    assert "2026-12-07" in got.out and "INCOMPLETE: dates from 2027-01" in got.out
    assert ("Offline" if offline else "no connection") in got.err
    assert store["calls"] == (0 if offline else 1)


@pytest.mark.parametrize("command", ["ics", "upcoming"])
def test_missing_dates_are_reported_where_the_output_cannot_show_them(
        reg, tmp_path, capsys, command):
    path = _file(reg, tmp_path, "2027-02-28")
    assert main([command, path]) == 0
    err = capsys.readouterr().err
    assert "not in this output" in err and "sla-report" in err


def test_no_business_days_means_no_download(reg, store, tmp_path):
    raw = reg.model_dump(mode="json")
    raw["obligations"] = [o for o in raw["obligations"] if o["trigger"]["kind"] == "event"]
    path = tmp_path / "events.yaml"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert main(["-j", "SG", "resolve", str(path)]) == 0
    assert store["calls"] == 0
