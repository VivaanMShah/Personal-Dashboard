"""Google Calendar events + Gmail unread (read-only)."""
from datetime import datetime, timedelta, timezone

from ..config import SECRETS, resolve

SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/gmail.readonly",
]
TOKEN = SECRETS / "google_token.json"


def get_creds(cfg, interactive=False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    elif interactive:
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(str(resolve(cfg["google"]["credentials_file"])), SCOPES)
        creds = flow.run_local_server(port=0)
    else:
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


def gmail(cfg):
    from googleapiclient.discovery import build

    g = cfg["google"]
    svc = build("gmail", "v1", credentials=get_creds(cfg), cache_discovery=False)
    res = svc.users().messages().list(userId="me", q=g["gmail_query"], maxResults=g.get("gmail_max", 15)).execute()
    out = []
    for m in res.get("messages", []):
        msg = svc.users().messages().get(
            userId="me", id=m["id"], format="metadata", metadataHeaders=["From", "Subject", "Date"]
        ).execute()
        h = {x["name"]: x["value"] for x in msg["payload"]["headers"]}
        sender = h.get("From", "").split("<")[0].strip().strip('"')
        out.append({
            "source": "gmail", "title": h.get("Subject", "(no subject)"), "from": sender,
            "snippet": msg.get("snippet", "")[:140],
            "url": f"https://mail.google.com/mail/u/0/#inbox/{m['id']}",
        })
    return out
