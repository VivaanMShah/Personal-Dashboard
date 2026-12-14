"""Google Calendar events + Gmail unread (read-only)."""
from datetime import datetime, timedelta, timezone

from ..config import SECRETS, resolve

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
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=g.get("calendar_days_ahead", 7))
    out = []
    for cal_id in g.get("calendar_ids", ["primary"]):
        res = svc.events().list(
            calendarId=cal_id, timeMin=now.isoformat(), timeMax=end.isoformat(),
            singleEvents=True, orderBy="startTime", maxResults=40,
        ).execute()
        for e in res.get("items", []):
            start = e["start"].get("dateTime") or e["start"].get("date")
            out.append({
                "source": "calendar", "title": e.get("summary", "(no title)"),
                "due": start, "url": e.get("htmlLink"), "where": e.get("location", ""),
            })
    return sorted(out, key=lambda x: x["due"] or "")


_meta = {}  # message id -> (headers, labels, snippet): a message's headers never change, so fetch each once


def gmail(cfg, judge=None):
    """Recent inbox mail from real people that's worth your attention (see agent/email_filter.py), read and unread.
    Each item has "unread". Filtered ones are included with "hidden": "<reason>" so the page can list them.
    Cheap to poll: two list calls, then metadata only for messages it hasn't seen yet."""
    import re
    from email.utils import parseaddr

    from googleapiclient.discovery import build

    from .. import email_filter as ef

    g = cfg["google"]
    q = re.sub(r"\bis:(un)?read\b", "", g["gmail_query"]).strip()
    svc = build("gmail", "v1", credentials=get_creds(cfg), cache_discovery=False)
    ids = [m["id"] for m in svc.users().messages().list(userId="me", q=q, maxResults=g.get("gmail_scan", 50)).execute().get("messages", [])]
    unread = {m["id"] for m in svc.users().messages().list(userId="me", q=q + " is:unread", maxResults=g.get("gmail_scan", 50)).execute().get("messages", [])}
    rules = ef.load_rules()
    people, hidden = [], []
    for mid in ids:
        if mid not in _meta:
            msg = svc.users().messages().get(
                userId="me", id=mid, format="metadata",
                metadataHeaders=["From", "Subject", "Date", "List-Unsubscribe", "List-Id", "Precedence", "Auto-Submitted"],
            ).execute()
            _meta[mid] = ({x["name"]: x["value"] for x in msg["payload"]["headers"]},
                          [l for l in msg.get("labelIds", []) if l != "UNREAD"], msg.get("snippet", ""))
        h, labels, snippet = _meta[mid]
        name, addr = parseaddr(h.get("From", ""))
        item = {
            "source": "gmail", "id": mid, "title": h.get("Subject", "(no subject)"),
            "from": (name or addr).strip().strip('"'), "from_email": addr.lower(),
            "snippet": snippet[:300], "date": h.get("Date", ""), "unread": mid in unread,
            "url": f"https://mail.google.com/mail/u/0/#inbox/{mid}",
        }
        why = ef.rule_check(h, labels, rules)
        if why:
            hidden.append({**item, "snippet": "", "hidden": why})
        else:
            people.append(item)
    for k in [k for k in _meta if k not in ids]:  # forget mail that left the window
        _meta.pop(k)
    verdicts = ef.judge(people, cfg, judge) if people else {}
    keep = []
    for it in people:
        v = verdicts.get(it["id"], {})
        sure = ef.must_keep(it)
        if v.get("relevant", True) or sure or ef._match(it["from_email"], rules["always"]):
            why = v.get("why", "") if v.get("relevant", True) else sure or "you always show this sender"
            keep.append({**it, "snippet": it["snippet"][:160], "why": why, "summary": v.get("summary", "")})
        else:
            hidden.append({**it, "snippet": "", "hidden": f"not relevant: {v.get('why') or 'generic'}"})
    return keep[: g.get("gmail_max", 25)] + hidden
