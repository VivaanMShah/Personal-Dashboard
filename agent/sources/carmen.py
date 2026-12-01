"""Carmen (Canvas) assignments: API token if set, else the calendar .ics feed."""
from datetime import date, datetime, timedelta, timezone

import requests


def fetch(cfg):
    c = cfg["carmen"]
    if c.get("api_token"):
        return _api(c)
    if c.get("ics_url"):
        return _ics(c)
    raise RuntimeError("Carmen not set up (add ics_url or api_token to config.toml)")


def _api(c):
    start = datetime.now(timezone.utc)
    end = start + timedelta(days=c.get("days_ahead", 10))
    r = requests.get(
        f"{c['base_url'].rstrip('/')}/api/v1/planner/items",
        headers={"Authorization": f"Bearer {c['api_token']}"},
        params={"start_date": start.isoformat(), "end_date": end.isoformat(), "per_page": 50},
        timeout=20,
    )
    r.raise_for_status()
    out = []
    for it in r.json():
        sub = it.get("submissions") or {}
        if isinstance(sub, dict) and (sub.get("submitted") or sub.get("excused")):
            continue
        p = it.get("plannable") or {}
        out.append({
            "source": "carmen", "title": p.get("title", "?"),
            "course": it.get("context_name", ""),
            "due": p.get("due_at") or it.get("plannable_date"),
            "url": c["base_url"].rstrip("/") + it.get("html_url", ""),
        })
    return sorted(out, key=lambda x: x["due"] or "")


def _ics(c):
    from icalendar import Calendar

    r = requests.get(c["ics_url"], timeout=20)
    r.raise_for_status()
    cal = Calendar.from_ical(r.content)
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=c.get("days_ahead", 10))
    out = []
    for ev in cal.walk("VEVENT"):
        dt = ev.get("DTSTART").dt
        if isinstance(dt, date) and not isinstance(dt, datetime):
            dt = datetime(dt.year, dt.month, dt.day, 23, 59, tzinfo=timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if not (now - timedelta(hours=6) <= dt <= end):
            continue
        summary = str(ev.get("SUMMARY", "?"))
        course = ""
        if summary.endswith("]") and "[" in summary:  # Canvas format: "HW 5 [CSE 2221]"
            summary, course = summary[: summary.rfind("[")].strip(), summary[summary.rfind("[") + 1 : -1]
        out.append({
            "source": "carmen", "title": summary, "course": course,
            "due": dt.isoformat(), "url": str(ev.get("URL", "")),
        })
    return sorted(out, key=lambda x: x["due"])
