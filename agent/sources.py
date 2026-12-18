"""Where the dashboard's data comes from. Each fetch returns a list of dicts; refresh.py runs them in parallel.

fetch_market   quotes from Yahoo Finance (no key)
fetch_news     headlines from RSS feeds
fetch_ical     iCal links: Canvas assignments as tasks, everything else as calendar events
fetch_notion   tasks from your Notion database; create(), update() and set_status() edit them
calendar       Google Calendar events (read-only)
gmail          unread Gmail (read-only)
"""

import html
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlparse

import feedparser
import pandas as pd
import requests
import yfinance as yf

from .config import SECRETS, resolve

# --- Yahoo Finance quotes ---
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

# yfinance keeps global state during a download; two at once can swap results. Everyone downloads through this.
YF_LOCK = threading.Lock()

NAMES = {
    "^GSPC": "S&P 500",
    "^IXIC": "Nasdaq",
    "^DJI": "Dow",
    "^RUT": "Russell 2000",
    "^VIX": "VIX",
    "^TNX": "10Y yield",
    "DX-Y.NYB": "Dollar idx",
    "CL=F": "WTI oil",
    "GC=F": "Gold",
    "BTC-USD": "Bitcoin",
}


def fetch_market(symbols):
    if not symbols:
        return []
    with YF_LOCK:
        df = yf.download(
            symbols, period="5d", interval="1d", progress=False, auto_adjust=False, group_by="ticker", threads=True
        )
    out = []
    for s in symbols:
        try:
            closes = (df[s]["Close"] if isinstance(df.columns, pd.MultiIndex) else df["Close"]).dropna()
            if len(closes) < 2:
                continue
            last, prev = float(closes.iloc[-1]), float(closes.iloc[-2])
            out.append(
                {
                    "symbol": s,
                    "name": NAMES.get(s, s),
                    "price": round(last, 2),
                    "change_pct": round((last / prev - 1) * 100, 2),
                    "asof": str(closes.index[-1].date()),
                }
            )
        except Exception:
            continue
    if not out:
        raise RuntimeError("no quotes returned (Yahoo down or rate limited)")
    return out


# --- News (RSS) ---
UA = {"User-Agent": "Mozilla/5.0 (personal dashboard)"}


_cache = {}  # url -> (etag, last_modified, items): polled every minute, so ask "changed since?" and reuse on 304


def _one(url, n):
    etag, mod, old = _cache.get(url, (None, None, None))
    hdr = {**UA, **({"If-None-Match": etag} if etag else {}), **({"If-Modified-Since": mod} if mod else {})}
    r = requests.get(url, headers=hdr if old else UA, timeout=15)
    if r.status_code == 304 and old:
        return old
    r.raise_for_status()
    items = _parse(r, url, n)
    _cache[url] = (r.headers.get("ETag"), r.headers.get("Last-Modified"), items)
    return items


def _parse(r, url, n):
    feed = feedparser.parse(r.content)
    src = feed.feed.get("title") or urlparse(url).netloc
    return [
        {
            "title": e.get("title", "").strip(),
            "url": e.get("link"),
            "source": _short(src, url),
            "published": e.get("published") or e.get("updated", ""),
            "summary": _summary(e),
            "image": _image(e),
        }
        for e in feed.entries[:n]
    ]


TAGS = re.compile(r"<[^>]+>")
SHORT = {
    "cnbc.com": "CNBC",
    "marketwatch.com": "MarketWatch",
    "bbc.co.uk": "BBC",
    "bbci.co.uk": "BBC",
    "npr.org": "NPR",
    "aljazeera.com": "Al Jazeera",
    "reuters.com": "Reuters",
    "apnews.com": "AP",
}


def _short(title, url):
    """'US Top News and Analysis' -> 'CNBC': name the outlet, not the feed."""
    host = urlparse(url).netloc.lower()
    for dom, name in SHORT.items():
        if host.endswith(dom):
            return name
    return title


def _summary(e, limit=240):
    text = html.unescape(TAGS.sub(" ", e.get("summary") or e.get("description") or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if text.lower().startswith((e.get("title") or "").lower()[:40]) and len(text) < len(e.get("title", "")) + 10:
        return ""  # some feeds repeat the title as the summary
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _image(e):
    for key in ("media_thumbnail", "media_content"):
        for m in e.get(key) or []:
            if m.get("url") and (key == "media_thumbnail" or str(m.get("medium", "image")) == "image"):
                return m["url"]
    for l in e.get("links") or []:
        if str(l.get("type", "")).startswith("image/") and l.get("href"):
            return l["href"]
    return None


def fetch_news(feeds, per_feed=6):
    items, errors = [], []
    with ThreadPoolExecutor(6) as ex:
        futs = {ex.submit(_one, u, per_feed): u for u in feeds}
        for f, u in futs.items():
            try:
                items += f.result()
            except Exception as e:
                errors.append(f"{urlparse(u).netloc}: {e}")
    seen, out = set(), []
    for it in items:
        key = it["title"].lower()[:60]
        if it["title"] and key not in seen:
            seen.add(key)
            out.append(it)
    return out, errors


# --- Calendars (iCal links) ---
# Guess what kind of work an item is from its title (a calendar feed has no type).
KINDS = [
    ("exam", r"\b(exam|midterm|final)\b"),
    ("quiz", r"\bquiz"),
    ("lab", r"\blab\b|post ?lab|pre ?lab"),
    ("project", r"\bproject|\bsdp\b|\bmilestone"),
    ("homework", r"\b(hw|homework|assignment|problem set|pset)\b"),
    ("reading", r"\bread(ing)?\b|\bchapter\b"),
    ("discussion", r"\bdiscussion|\breply"),
]
ICAL_LINKS = ("canvas", "calendar", "calendar_2")  # the [ical] keys that hold links
CANVAS_UID = re.compile(r"^event-(sub-)?assignment")  # how Canvas marks an assignment, as opposed to an event
_feeds = {}  # link -> its last good calendar, used while that link is down


def kind_of(title: str) -> str:
    t = (title or "").lower()
    for k, pat in KINDS:
        if re.search(pat, t):
            return k
    return "assignment"


def ical_links(cfg) -> list[str]:
    c = cfg.get("ical", {})
    return [c[k] for k in ICAL_LINKS if c.get(k)]


def fetch_ical(cfg):
    """Every iCal link: (items, errors). Canvas assignments come back as tasks (source "canvas"), the rest as events
    (source "calendar"). One bad link doesn't hide the others, and errors never contain the (private) link."""
    from icalendar import Calendar

    out, errors = [], []
    for n, url in enumerate(ical_links(cfg), 1):
        try:
            r = requests.get(url, timeout=20)
            r.raise_for_status()
            _feeds[url] = Calendar.from_ical(r.content)
        except requests.HTTPError as e:
            errors.append(f"link {n}: error {e.response.status_code}")
        except requests.RequestException:
            errors.append(f"link {n}: couldn't reach it")
        except ValueError:
            errors.append(f"link {n}: that isn't an iCal calendar")
        if url in _feeds:
            out += _read_ical(_feeds[url], cfg)
    return sorted(out, key=lambda x: x["due"]), errors


def _read_ical(cal, cfg, now=None):
    now = now or datetime.now(UTC)
    c = cfg.get("ical", {})
    work_from = now - timedelta(hours=c.get("keep_past_hours", 48))  # so the page can ask "did you hand it in?"
    work_to = now + timedelta(days=c.get("days_ahead", 21))
    events_to = now + timedelta(days=cfg.get("google", {}).get("calendar_days_ahead", 7))
    name = str(cal.get("X-WR-CALNAME", "") or "Calendar")
    events = [e for e in cal.walk("VEVENT") if e.get("DTSTART")]
    moved = {}  # uid -> the original times of single occurrences that were edited
    for e in events:
        if e.get("RECURRENCE-ID"):
            moved.setdefault(str(e.get("UID")), set()).add(_wall(e["RECURRENCE-ID"].dt, e["DTSTART"].dt))
    out = []
    for e in events:
        if str(e.get("STATUS", "")).upper() == "CANCELLED":
            continue
        uid, title = str(e.get("UID", "")), str(e.get("SUMMARY") or "(no title)")
        start, url = e["DTSTART"].dt, str(e.get("URL", ""))
        if CANVAS_UID.match(uid):
            item = canvas_task(title, start, url)
            if work_from <= datetime.fromisoformat(item["due"]) <= work_to:
                out.append({**item, "uid": uid, "via": "ical"})
            continue
        length = _length(e, start)
        for s in _occurrences(e, start, now - length, events_to, moved.get(uid, set())):
            if _aware(s) + length > now and _aware(s) <= events_to:
                out.append(
                    {
                        "source": "calendar",
                        "title": title,
                        "due": s.isoformat(),
                        "url": url,
                        "where": str(e.get("LOCATION", "")),
                        "calendar": name,
                        "uid": uid,
                        "via": "ical",
                    }
                )
    return out


def canvas_task(title, start, url):
    """A Canvas calendar entry as a task. Titles look like "HW 5 [CSE 2221]"; an all-day one is due at 11:59 PM."""
    course = ""
    if title.endswith("]") and "[" in title:
        title, course = title[: title.rfind("[")].strip(), title[title.rfind("[") + 1 : -1]
    if not isinstance(start, datetime):
        start = datetime(start.year, start.month, start.day, 23, 59)
    return {
        "source": "canvas",
        "title": title,
        "course": course,
        "due": start.astimezone().isoformat(),
        "url": url,
        "kind": kind_of(title),
    }


def _aware(d) -> datetime:
    """A date or a time without a timezone means this PC's local time."""
    return (d if isinstance(d, datetime) else datetime(d.year, d.month, d.day)).astimezone()


def _length(e, start) -> timedelta:
    if e.get("DTEND"):
        return max(_aware(e["DTEND"].dt) - _aware(start), timedelta(0))
    if e.get("DURATION"):
        return e["DURATION"].dt
    return timedelta(0) if isinstance(start, datetime) else timedelta(days=1)


def _wall(v, start) -> datetime:
    """A time on the event's own clock, without a timezone, so "9am every Monday" stays 9am when the clocks change."""
    if not isinstance(v, datetime):
        return datetime(v.year, v.month, v.day)
    tz = start.tzinfo if isinstance(start, datetime) else None
    return (v.astimezone(tz) if v.tzinfo and tz else v).replace(tzinfo=None)


def _occurrences(e, start, lo, hi, skip):
    """The event's start times between lo and hi (just its own start when it doesn't repeat)."""
    if not e.get("RRULE"):
        return [start]
    from dateutil.rrule import rrulestr

    rule = dict(e["RRULE"])
    until = (rule.pop("UNTIL", None) or [None])[0]
    if until:
        until = (
            _wall(until, start) if isinstance(until, datetime) else datetime(until.year, until.month, until.day, 23, 59)
        )
    text = ";".join(f"{k}={','.join(str(x) for x in (v if isinstance(v, list) else [v]))}" for k, v in rule.items())
    first = _wall(start, start)
    ex = e.get("EXDATE") or []
    skip = skip | {_wall(d.dt, start) for x in (ex if isinstance(ex, list) else [ex]) for d in x.dts}
    out = []
    day = timedelta(days=1)  # a day of slack each side: the caller checks the exact times
    for w in rrulestr(text, dtstart=first).between(_wall(lo, start) - day, _wall(hi, start) + day, inc=True):
        if w in skip or (until and w > until):
            continue
        out.append(w.replace(tzinfo=start.tzinfo) if isinstance(start, datetime) else w.date())
    return out


# --- Notion ---
API = "https://api.notion.com/v1"
_meta_cache = {"at": 0, "val": None}


def _text(prop):
    if not prop:
        return ""
    t = prop.get("type")
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in prop.get(t, []))
    if t in ("status", "select"):
        return (prop.get(t) or {}).get("name", "")
    if t == "checkbox":
        return "Done" if prop.get("checkbox") else ""
    if t == "date":
        return (prop.get("date") or {}).get("start", "")
    return ""


def _conf(cfg):
    n = cfg.get("notion", {})
    if not (n.get("token") and n.get("database_id")):
        raise RuntimeError("Notion not set up (add token + database_id)")
    return n


def _headers(n):
    return {"Authorization": f"Bearer {n['token']}", "Notion-Version": "2022-06-28"}


def _check(r):
    if r.status_code >= 400:
        try:
            msg = r.json().get("message", r.text)
        except Exception:
            msg = r.text
        if r.status_code == 403:
            msg = "The Notion integration can't edit this database. In notion.so/my-integrations, turn on Update and Insert content."
        raise RuntimeError(f"Notion {r.status_code}: {msg}"[:300])
    return r.json()


def fetch_notion(cfg):
    n = _conf(cfg)
    out, cursor = [], None
    done = {v.lower() for v in n.get("done_values", [])}
    for _ in range(5):  # up to 500 rows
        body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
        r = requests.post(f"{API}/databases/{n['database_id']}/query", headers=_headers(n), json=body, timeout=20)
        r.raise_for_status()
        data = r.json()
        for page in data.get("results", []):
            props = page.get("properties", {})
            status = _text(props.get(n.get("status_prop", "Status")))
            if status.lower() in done:
                continue
            out.append(
                {
                    "source": "notion",
                    "id": page.get("id"),
                    "title": _text(props.get(n.get("title_prop", "Name"))) or "(untitled)",
                    "due": _text(props.get(n.get("date_prop", "Due"))) or None,
                    "status": status,
                    "url": page.get("url"),
                    "priority": _text(props.get(n.get("priority_prop", "Priority"))) or None,
                    "type": _text(props.get(n.get("type_prop", "Task Type"))) or None,
                }
            )
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return sorted(out, key=lambda x: (x["due"] is None, x["due"] or ""))


def meta(cfg):
    """Column kinds and the choices for Status / Priority / Task Type (cached 10 min)."""
    if _meta_cache["val"] and time.time() - _meta_cache["at"] < 600:
        return _meta_cache["val"]
    n = _conf(cfg)
    r = requests.get(f"{API}/databases/{n['database_id']}", headers=_headers(n), timeout=20)
    props = _check(r).get("properties", {})

    def opts(name):
        p = props.get(name) or {}
        return (
            [o["name"] for o in (p.get(p.get("type"), {}) or {}).get("options", [])]
            if p.get("type") in ("select", "status")
            else []
        )

    sp = n.get("status_prop", "Status")
    val = {
        "title": n.get("title_prop", "Name"),
        "status_kind": (props.get(sp) or {}).get("type"),
        "statuses": opts(sp),
        "priorities": opts(n.get("priority_prop", "Priority")),
        "types": opts(n.get("type_prop", "Task Type")),
        "has_date": (props.get(n.get("date_prop", "Due")) or {}).get("type") == "date",
    }
    _meta_cache.update(at=time.time(), val=val)
    return val


def _date(due):
    """'2026-12-04T15:00' (your local time) -> ISO with offset so Notion doesn't read it as UTC."""
    if not due:
        return None
    if "T" not in due:
        return {"start": due[:10]}
    return {"start": datetime.fromisoformat(due).astimezone().isoformat(timespec="minutes")}


def _status_value(kind, name):
    if kind == "checkbox":
        return {"checkbox": name == "Done"}
    return {kind or "status": {"name": name}}


def create(cfg, title, due=None, priority=None, task_type=None):
    n = _conf(cfg)
    m = meta(cfg)
    props = {m["title"]: {"title": [{"text": {"content": title.strip()[:200]}}]}}
    if due and m["has_date"]:
        props[n.get("date_prop", "Due")] = {"date": _date(due)}
    if priority and priority in m["priorities"]:
        props[n.get("priority_prop", "Priority")] = {"select": {"name": priority}}
    if task_type and task_type in m["types"]:
        props[n.get("type_prop", "Task Type")] = {"select": {"name": task_type}}
    start = n.get("new_status")
    if start and (start in m["statuses"]):
        props[n.get("status_prop", "Status")] = _status_value(m["status_kind"], start)
    r = requests.post(
        f"{API}/pages",
        headers=_headers(n),
        json={"parent": {"database_id": n["database_id"]}, "properties": props},
        timeout=20,
    )
    page = _check(r)
    return {"id": page.get("id"), "url": page.get("url")}


def set_status(cfg, page_id, status):
    n = _conf(cfg)
    m = meta(cfg)
    if m["status_kind"] != "checkbox" and m["statuses"] and status not in m["statuses"]:
        raise RuntimeError(f"Notion has no status called {status!r}")
    body = {"properties": {n.get("status_prop", "Status"): _status_value(m["status_kind"], status)}}
    _check(requests.patch(f"{API}/pages/{page_id}", headers=_headers(n), json=body, timeout=20))
    return True


def done_status(cfg):
    """The status that means finished: first of done_values that the database actually has."""
    m = meta(cfg)
    for v in cfg["notion"].get("done_values", ["Done"]):
        if m["status_kind"] == "checkbox" or v in m["statuses"]:
            return v
    return "Done"


def update(cfg, page_id, title=None, due=..., status=None, priority=..., task_type=...):
    """Edit one task like you would in Notion. `...` = leave as is; None for due/priority/type clears it."""
    n = _conf(cfg)
    m = meta(cfg)
    props = {}
    if title is not None:
        if not title.strip():
            raise RuntimeError("title can't be empty")
        props[m["title"]] = {"title": [{"text": {"content": title.strip()[:200]}}]}
    if due is not ... and m["has_date"]:
        props[n.get("date_prop", "Due")] = {"date": _date(due) if due else None}
    if status is not None:
        if m["status_kind"] != "checkbox" and m["statuses"] and status not in m["statuses"]:
            raise RuntimeError(f"Notion has no status called {status!r}")
        props[n.get("status_prop", "Status")] = _status_value(m["status_kind"], status)
    if priority is not ...:
        if priority and priority not in m["priorities"]:
            raise RuntimeError(f"Notion has no priority called {priority!r}")
        props[n.get("priority_prop", "Priority")] = {"select": {"name": priority} if priority else None}
    if task_type is not ...:
        if task_type and task_type not in m["types"]:
            raise RuntimeError(f"Notion has no type called {task_type!r}")
        props[n.get("type_prop", "Task Type")] = {"select": {"name": task_type} if task_type else None}
    if not props:
        return False
    _check(requests.patch(f"{API}/pages/{page_id}", headers=_headers(n), json={"properties": props}, timeout=20))
    return True


# --- Google Calendar and Gmail ---
SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/gmail.readonly",
]
TOKEN = SECRETS / "google_token.json"


EXPIRED = "Google sign-in expired. Sign in again in Settings (on the PC)"


def get_creds(cfg, interactive=False):
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:  # revoked, or the 7-day limit of a Google app still in "Testing"
            if not interactive:
                raise RuntimeError(EXPIRED)
            creds = None
    else:
        creds = None
    if not creds and interactive:
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(str(resolve(cfg["google"]["credentials_file"])), SCOPES)
        creds = flow.run_local_server(port=0)
    elif not creds:
        raise RuntimeError("Google not authorized. Run: dash auth google (on the PC)")
    TOKEN.write_text(creds.to_json())
    return creds


def calendar(cfg):
    from googleapiclient.discovery import build

    g = cfg["google"]
    svc = build("calendar", "v3", credentials=get_creds(cfg), cache_discovery=False)
    now = datetime.now(UTC)
    end = now + timedelta(days=g.get("calendar_days_ahead", 7))
    out = []
    for cal_id in g.get("calendar_ids", ["primary"]):
        res = (
            svc.events()
            .list(
                calendarId=cal_id,
                timeMin=now.isoformat(),
                timeMax=end.isoformat(),
                singleEvents=True,
                orderBy="startTime",
                maxResults=40,
            )
            .execute()
        )
        for e in res.get("items", []):
            start = e["start"].get("dateTime") or e["start"].get("date")
            uid = e.get("iCalUID", "")
            if CANVAS_UID.match(uid):  # a Canvas feed you added to Google Calendar
                when = datetime.fromisoformat(start) if "T" in start else date.fromisoformat(start)
                item = canvas_task(e.get("summary", "(no title)"), when, e.get("htmlLink"))
            else:
                item = {
                    "source": "calendar",
                    "title": e.get("summary", "(no title)"),
                    "due": start,
                    "url": e.get("htmlLink"),
                    "where": e.get("location", ""),
                    "calendar": "Google",
                }
            out.append({**item, "uid": uid, "via": "google"})
    return sorted(out, key=lambda x: x["due"] or "")


_meta = {}  # message id -> (headers, labels, snippet): a message's headers never change, so fetch each once


def gmail(cfg, judge=None):
    """Recent inbox mail from real people that's worth your attention (see agent/email_filter.py), read and unread.
    Each item has "unread". Filtered ones are included with "hidden": "<reason>" so the page can list them.
    Cheap to poll: two list calls, then metadata only for messages it hasn't seen yet."""
    import re
    from email.utils import parseaddr

    from googleapiclient.discovery import build

    from . import email_filter

    g = cfg["google"]
    q = re.sub(r"\bis:(un)?read\b", "", g["gmail_query"]).strip()
    svc = build("gmail", "v1", credentials=get_creds(cfg), cache_discovery=False)
    ids = [
        m["id"]
        for m in svc.users()
        .messages()
        .list(userId="me", q=q, maxResults=g.get("gmail_scan", 50))
        .execute()
        .get("messages", [])
    ]
    unread = {
        m["id"]
        for m in svc.users()
        .messages()
        .list(userId="me", q=q + " is:unread", maxResults=g.get("gmail_scan", 50))
        .execute()
        .get("messages", [])
    }
    rules = email_filter.load_rules()
    people, hidden = [], []
    for mid in ids:
        if mid not in _meta:
            msg = (
                svc.users()
                .messages()
                .get(
                    userId="me",
                    id=mid,
                    format="metadata",
                    metadataHeaders=[
                        "From",
                        "Subject",
                        "Date",
                        "List-Unsubscribe",
                        "List-Id",
                        "Precedence",
                        "Auto-Submitted",
                    ],
                )
                .execute()
            )
            _meta[mid] = (
                {x["name"]: x["value"] for x in msg["payload"]["headers"]},
                [l for l in msg.get("labelIds", []) if l != "UNREAD"],
                msg.get("snippet", ""),
            )
        h, labels, snippet = _meta[mid]
        name, addr = parseaddr(h.get("From", ""))
        item = {
            "source": "gmail",
            "id": mid,
            "title": h.get("Subject", "(no subject)"),
            "from": (name or addr).strip().strip('"'),
            "from_email": addr.lower(),
            "snippet": snippet[:300],
            "date": h.get("Date", ""),
            "unread": mid in unread,
            "url": f"https://mail.google.com/mail/u/0/#inbox/{mid}",
        }
        why = email_filter.rule_check(h, labels, rules)
        if why:
            hidden.append({**item, "snippet": "", "hidden": why})
        else:
            people.append(item)
    for k in [k for k in _meta if k not in ids]:  # forget mail that left the window
        _meta.pop(k)
    verdicts = email_filter.judge(people, cfg, judge) if people else {}
    keep = []
    for it in people:
        v = verdicts.get(it["id"], {})
        sure = email_filter.must_keep(it)
        if v.get("relevant", True) or sure or email_filter._match(it["from_email"], rules["always"]):
            why = v.get("why", "") if v.get("relevant", True) else sure or "you always show this sender"
            keep.append({**it, "snippet": it["snippet"][:160], "why": why, "summary": v.get("summary", "")})
        else:
            hidden.append({**it, "snippet": "", "hidden": f"not relevant: {v.get('why') or 'generic'}"})
    return keep[: g.get("gmail_max", 25)] + hidden
