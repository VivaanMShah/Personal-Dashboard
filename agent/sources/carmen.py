"""Carmen (Canvas) assignments: API token if set, else the calendar .ics feed."""
import re
from datetime import date, datetime, timedelta, timezone

import requests

# Guess what kind of work an item is from its title (the .ics feed has no type).
KINDS = [
    ("exam", r"\b(exam|midterm|final)\b"), ("quiz", r"\bquiz"), ("lab", r"\blab\b|post ?lab|pre ?lab"),
    ("project", r"\bproject|\bsdp\b|\bmilestone"), ("homework", r"\b(hw|homework|assignment|problem set|pset)\b"),
    ("reading", r"\bread(ing)?\b|\bchapter\b"), ("discussion", r"\bdiscussion|\breply"),
]


def kind_of(title: str, plannable_type: str = "") -> str:
    pt = (plannable_type or "").lower()
    if pt in ("quiz", "discussion_topic"):
        return "quiz" if pt == "quiz" else "discussion"
    t = (title or "").lower()
    for k, pat in KINDS:
        if re.search(pat, t):
            return k
    return "assignment"


def fetch(cfg):
    c = cfg["carmen"]
    if c.get("api_token"):
        return _api(c)
    if c.get("ics_url"):
        return _ics(c)
    raise RuntimeError("Carmen not set up (add ics_url or api_token to config.toml)")


def _api(c):
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=7)  # catch work that's past due but still missing
    end = now + timedelta(days=c.get("days_ahead", 21))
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
        due = p.get("due_at") or it.get("plannable_date")
        missing = isinstance(sub, dict) and bool(sub.get("missing"))
        if due and due < now.isoformat() and not missing:
            continue  # past and not flagged missing: nothing to do
        out.append({
            "source": "carmen", "title": p.get("title", "?"),
            "course": it.get("context_name", ""),
            "due": due,
            "url": c["base_url"].rstrip("/") + it.get("html_url", ""),
            "kind": kind_of(p.get("title", ""), it.get("plannable_type", "")),
            "points": p.get("points_possible"),
            "missing": missing,
        })
    return sorted(out, key=lambda x: x["due"] or "")


def _ics(c):
    from icalendar import Calendar

    r = requests.get(c["ics_url"], timeout=20)
    r.raise_for_status()
    cal = Calendar.from_ical(r.content)
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=c.get("days_ahead", 21))
    out = []
    for ev in cal.walk("VEVENT"):
        dt = ev.get("DTSTART").dt
        if isinstance(dt, date) and not isinstance(dt, datetime):
            dt = datetime(dt.year, dt.month, dt.day, 23, 59, tzinfo=timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        # keep just-passed deadlines for a while so the page can ask "did you hand it in?"
        if not (now - timedelta(hours=c.get("keep_past_hours", 48)) <= dt <= end):
            continue
        summary = str(ev.get("SUMMARY", "?"))
        course = ""
        if summary.endswith("]") and "[" in summary:  # Canvas format: "HW 5 [CSE 2221]"
            summary, course = summary[: summary.rfind("[")].strip(), summary[summary.rfind("[") + 1 : -1]
        out.append({
            "source": "carmen", "title": summary, "course": course,
            "due": dt.isoformat(), "url": str(ev.get("URL", "")), "kind": kind_of(summary),
        })
    return sorted(out, key=lambda x: x["due"])
