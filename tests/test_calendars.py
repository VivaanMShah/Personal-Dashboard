"""iCal links: Canvas assignments vs events, repeating events, and a link that's down."""

from datetime import UTC, datetime, timedelta

import pytest
import requests
from icalendar import Calendar

from agent import refresh, sources

NOW = datetime(2026, 3, 2, 12, 0, tzinfo=UTC)  # a Monday; US clocks change on Mar 8


def cal(*events):
    body = "".join(f"BEGIN:VEVENT\r\n{e.strip().replace(chr(10), chr(13) + chr(10))}\r\nEND:VEVENT\r\n" for e in events)
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nX-WR-CALNAME:Home\r\n{body}END:VCALENDAR\r\n"


def read(*events, **ical):
    return sources._read_ical(Calendar.from_ical(cal(*events)), {"ical": ical}, NOW)


def test_canvas_assignment_is_a_task_and_canvas_event_is_not():
    hw = "UID:event-assignment-1\nDTSTART;VALUE=DATE:20260304\nSUMMARY:HW 5 [CSE 2221]\nURL:https://c/1"
    talk = "UID:event-calendar-event-2\nDTSTART:20260304T150000Z\nDTEND:20260304T160000Z\nSUMMARY:Review session"
    a, b = read(hw, talk)
    assert (a["source"], a["title"], a["course"], a["kind"]) == ("canvas", "HW 5", "CSE 2221", "homework")
    due = datetime.fromisoformat(a["due"]).astimezone()
    assert (due.day, due.hour, due.minute) == (4, 23, 59)  # 11:59 PM here, not UTC
    assert (b["source"], b["title"], b["calendar"]) == ("calendar", "Review session", "Home")


def test_windows():
    old = "UID:event-assignment-1\nDTSTART:20260301T120000Z\nSUMMARY:Just passed"
    older = "UID:event-assignment-2\nDTSTART:20260220T120000Z\nSUMMARY:Long gone"
    running = "UID:3\nDTSTART:20260302T110000Z\nDTEND:20260302T130000Z\nSUMMARY:Now"
    ended = "UID:4\nDTSTART:20260302T090000Z\nDTEND:20260302T100000Z\nSUMMARY:Over"
    far = "UID:5\nDTSTART:20260320T090000Z\nSUMMARY:Far"
    assert {x["title"] for x in read(old, older, running, ended, far)} == {"Just passed", "Now"}


def test_repeating_event_keeps_its_hour_skips_and_moves():
    weekly = (
        "UID:r\nDTSTART;TZID=America/New_York:20260105T090000\nDTEND;TZID=America/New_York:20260105T100000\n"
        "RRULE:FREQ=DAILY;UNTIL=20260309T130000Z\nEXDATE;TZID=America/New_York:20260304T090000\nSUMMARY:Standup"
    )
    moved = (
        "UID:r\nRECURRENCE-ID;TZID=America/New_York:20260305T090000\nDTSTART;TZID=America/New_York:20260305T140000\n"
        "DTEND;TZID=America/New_York:20260305T150000\nSUMMARY:Standup (late)"
    )
    cfg = {"google": {"calendar_days_ahead": 14}}  # past the end of the series
    found = sources._read_ical(Calendar.from_ical(cal(weekly, moved)), cfg, NOW)
    got = sorted(x["due"][:16] for x in found)
    assert got == [
        f"2026-03-{d}" for d in ("02T09:00", "03T09:00", "05T14:00", "06T09:00", "07T09:00", "08T09:00", "09T09:00")
    ]


def test_all_day_and_cancelled():
    trip = "UID:t\nDTSTART;VALUE=DATE:20260301\nDTEND;VALUE=DATE:20260305\nSUMMARY:Trip"
    bday = "UID:b\nDTSTART;VALUE=DATE:20200304\nRRULE:FREQ=YEARLY\nSUMMARY:Birthday"
    off = "UID:c\nDTSTART:20260303T150000Z\nSTATUS:CANCELLED\nSUMMARY:Off"
    assert {(x["title"], x["due"]) for x in read(trip, bday, off)} == {
        ("Trip", "2026-03-01"),
        ("Birthday", "2026-03-04"),
    }


def test_a_dead_link_keeps_its_last_events_and_never_shows_the_link(monkeypatch):
    soon = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y%m%dT%H%M%SZ")
    up = {"ok": True}

    class R:
        def __init__(self, text):
            self.content = text.encode()

        def raise_for_status(self):
            pass

    def get(url, timeout):
        if "dead" in url or not up["ok"]:
            raise requests.ConnectionError(f"{url} refused")
        return R("<html>sign in</html>" if "html" in url else cal(f"UID:1\nDTSTART:{soon}\nSUMMARY:Dinner"))

    monkeypatch.setattr(sources, "_feeds", {})
    monkeypatch.setattr(sources.requests, "get", get)
    cfg = {
        "ical": {"canvas": "https://dead/secret", "calendar": "https://x/secret", "calendar_2": "https://html/secret"}
    }
    items, errors = sources.fetch_ical(cfg)
    assert [x["title"] for x in items] == ["Dinner"] and len(errors) == 2 and "secret" not in str(errors)
    up["ok"] = False
    items, errors = sources.fetch_ical(cfg)
    assert [x["title"] for x in items] == ["Dinner"] and len(errors) == 3
    assert sources.fetch_ical({}) == ([], [])  # none set up is not an error


@pytest.mark.parametrize("google_err", [None, "expired"])
def test_agenda_merges_and_survives_a_google_outage(google_err):
    day = (datetime.now() + timedelta(days=1)).isoformat(timespec="minutes")
    ev = lambda title, via, src="calendar", uid=None: {
        "source": src,
        "title": title,
        "due": day,
        "via": via,
        "uid": uid or title,
    }
    ical = [ev("HW 5", "ical", "canvas", "a"), ev("Class", "ical")]
    google = [ev("HW 5", "google", "canvas", "a"), ev("Dentist", "google")]
    res = {"calendar": ([], google_err) if google_err else (google, None), "ical": ((ical, []), None)}
    prev = {"tasks": [], "calendar": [ev("Dentist", "google")]}
    work, events = refresh._agenda(res, {}, prev)
    assert [x["title"] for x in work] == ["HW 5"] and {x["title"] for x in events} == {"Class", "Dentist"}
