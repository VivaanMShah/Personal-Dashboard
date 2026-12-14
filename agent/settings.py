"""What the Settings page can change in config.toml: the list of fields, checking a value, and testing a connection.

Secrets go in but never come back out: the page only learns whether one is set. Anything that runs a program or decides
where the server listens (start_cmd, host, folders, blocked commands) is left out on purpose, edit those in the file.
"""
import re

from . import config

# (group id, title, blurb, [(section, key, label, kind, hint)])
# kinds: secret, text, url, number:min:max, bool, list, choice:a|b|c
GROUPS = [
    ("carmen", "Carmen", "Assignments and due dates.", [
        ("carmen", "ics_url", "Calendar feed link", "secret", "Carmen > Calendar > Calendar Feed. Ends in .ics"),
        ("carmen", "api_token", "Access token", "secret", "Optional. Account > Settings > New Access Token. Gives the full to-do list"),
        ("carmen", "days_ahead", "Days ahead to show", "number:1:180", ""),
    ]),
    ("notion", "Notion", "Two-way tasks.", [
        ("notion", "token", "Integration secret", "secret", "notion.so/my-integrations. Starts with ntn_ or secret_"),
        ("notion", "database_id", "Tasks database", "secret", "Paste the database's link or its ID, and connect the integration to it"),
        ("notion", "title_prop", "Name column", "text", ""),
        ("notion", "date_prop", "Due date column", "text", ""),
        ("notion", "status_prop", "Status column", "text", ""),
    ]),
    ("google", "Google", "Calendar and Gmail, read only.", [
        ("google", "calendar_days_ahead", "Calendar days ahead", "number:1:60", ""),
        ("google", "gmail_query", "Which emails to check", "text", "Same search words as Gmail"),
    ]),
    ("reddit", "Reddit and news", "The Breaking tab.", [
        ("breaking", "reddit_client_id", "Reddit app ID", "secret", "reddit.com/prefs/apps, type \"script\". Optional"),
        ("breaking", "reddit_client_secret", "Reddit app secret", "secret", ""),
        ("breaking", "subreddits", "Subreddits", "list", "Separate with commas"),
        ("breaking", "topics", "Topics to follow", "list", "Separate with commas"),
    ]),
    ("alerts", "Alerts", "Where and when you get pinged.", [
        ("alerts", "hermes_chat", "Send through the Hermes bot", "choice:|discord|telegram", ""),
        ("alerts", "ntfy_topic", "ntfy topic", "secret", "Optional phone push. Use a long random name: anyone who knows it can read your alerts"),
        ("alerts", "toast", "Windows notifications", "bool", ""),
        ("alerts", "quiet_hours", "Quiet hours", "hours", "Like 23:30-07:30. Empty = never quiet"),
        ("alerts", "move_pct", "Alert when a stock moves (%)", "number:0.5:50", ""),
        ("alerts", "calendar_minutes", "Minutes before an event", "number:0:240", ""),
        ("server", "public_url", "Your Tailscale address", "url", "Used for links in alerts. Like https://<pc>.<tailnet>.ts.net/hermes"),
    ]),
    ("agent", "Agent", "What runs on its own.", [
        ("autopilot", "enabled", "Autopilot", "bool", ""),
        ("autopilot", "mode", "Autopilot may", "choice:act|suggest", "act = does things (with Undo), suggest = only proposes"),
        ("brief", "enabled", "Daily brief", "bool", ""),
        ("ai", "claude_fallback", "Use Claude when the local model is off", "bool", "Costs money. Off = skip until the model is back"),
        ("invest", "sec_user_agent", "SEC contact", "text", "Your name and email. The SEC asks for it before it serves filings"),
    ]),
]
FIELDS = {(s, k): kind for _, _, _, fs in GROUPS for s, k, _, kind, _ in fs}
DEFAULTS = {("autopilot", "enabled"): False, ("autopilot", "mode"): "act", ("ai", "claude_fallback"): False}


def view(cfg: dict) -> list:
    out = []
    for gid, title, blurb, fields in GROUPS:
        rows = []
        for s, k, label, kind, hint in fields:
            v = cfg.get(s, {}).get(k, DEFAULTS.get((s, k)))
            row = {"section": s, "key": k, "label": label, "kind": kind.split(":")[0], "hint": hint}
            if kind == "secret":
                row["set"] = bool(v)
            else:
                row["value"] = v
            if kind.startswith("choice:"):
                row["options"] = kind[7:].split("|")
            rows.append(row)
        out.append({"id": gid, "title": title, "blurb": blurb, "fields": rows})
    return out


def clean(section: str, key: str, value):
    """The value to store, or ValueError with a message for the page."""
    kind = FIELDS.get((section, key))
    if not kind:
        raise ValueError("That setting can't be changed here")
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError("Must be on or off")
        return value
    if kind == "list":
        items = value if isinstance(value, list) else str(value).split(",")
        return list(dict.fromkeys(x for x in (str(i).strip()[:80] for i in items) if x))[:40]
    if kind.startswith("number:"):
        lo, hi = (float(x) for x in kind.split(":")[1:])
        try:
            n = float(value)
        except (TypeError, ValueError):
            raise ValueError("Must be a number")
        if not lo <= n <= hi:  # also catches NaN
            raise ValueError(f"Must be between {lo:g} and {hi:g}")
        return int(n) if n == int(n) else n
    v = str(value if value is not None else "").strip()
    if len(v) > 500 or re.search(r"[\x00-\x1f\x7f]", v):
        raise ValueError("Too long, or has characters that don't belong")
    if kind.startswith("choice:") and v not in kind[7:].split("|"):
        raise ValueError("Not one of the choices")
    if kind == "hours" and v and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d", v):
        raise ValueError("Write it like 23:30-07:30")
    if kind == "url" and v and not re.fullmatch(r"https?://[^\s/]+\S*", v):
        raise ValueError("Must start with https://")
    if (section, key) == ("carmen", "ics_url") and v:
        v = re.sub(r"^webcal://", "https://", v)
        if not re.fullmatch(r"https://\S+\.ics(\?\S*)?", v):
            raise ValueError("Should start with https:// and end in .ics")
    if (section, key) == ("notion", "database_id") and v:
        m = re.search(r"[0-9a-f]{32}", v.split("?")[0].replace("-", "").lower())  # the part after ? is the view, not the database
        if not m:
            raise ValueError("No database ID found in that")
        v = m.group(0)
    return v


def save(changes: list) -> None:
    """All or nothing: every value is checked before the first one is written."""
    todo = []
    for c in changes:
        try:
            todo.append((c["section"], c["key"], clean(c["section"], c["key"], c["value"])))
        except ValueError as e:
            raise ValueError(f"{c['key']}: {e}")
    config.set_values(todo)


def test(what: str, cfg: dict) -> dict:
    """Really fetch from a source. Errors are put in plain words, since the raw ones can contain the private link."""
    import requests
    from .sources import carmen, google_src, notion
    run = {"carmen": carmen.fetch, "notion": notion.fetch, "google": google_src.calendar}.get(what)
    if not run:
        raise ValueError("Nothing to test there")
    try:
        n = len(run(cfg) or [])
        return {"ok": True, "message": f"Works: {n} item{'' if n == 1 else 's'} found"}
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else 0
        why = {401: "the key was refused", 403: "no permission", 404: "not found, check the link or ID"}.get(code, f"error {code}")
        return {"ok": False, "message": f"Didn't work: {why}"}
    except requests.RequestException:
        return {"ok": False, "message": "Couldn't reach it. Check the link and your internet"}
    except RuntimeError as e:  # the sources' own messages ("Notion 401: ...")
        return {"ok": False, "message": re.sub(r"https?://\S+", "(link)", str(e))[:200]}
    except Exception as e:
        return {"ok": False, "message": f"Didn't work ({type(e).__name__}). Is it filled in?"}
