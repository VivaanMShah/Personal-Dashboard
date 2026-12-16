"""Paths (ROOT, DATA, SECRETS) and config.toml: load() reads it fresh each call, set_values() edits lines in place."""

import json
import os
import re
import threading
import tomllib
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from . import loops

# ---- Paths (ROOT, DATA, SECRETS) and config.toml: load() reads it fresh each call, set_values() edits lines in place.
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SECRETS = ROOT / "secrets"
DATA.mkdir(exist_ok=True)
SECRETS.mkdir(exist_ok=True)
_write_lock = threading.Lock()


def load() -> dict:
    """config.toml as a dict (config.example.toml until you make one). Cheap enough to call per request."""
    path = ROOT / "config.toml"
    if not path.exists():
        path = ROOT / "config.example.toml"
    with open(path, "rb") as f:
        return tomllib.load(f)


def resolve(p: str) -> Path:
    """A config path, relative to the project folder unless absolute."""
    path = Path(p)
    return path if path.is_absolute() else ROOT / path


def _split_comment(rest: str) -> tuple[str, str]:
    """('value', '# comment') of what follows the `=`; a # inside quotes belongs to the value."""
    quote = None
    for i, ch in enumerate(rest):
        if quote:
            if ch == quote and not (quote == '"' and rest[i - 1] == "\\"):
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            return rest[:i].strip(), rest[i:]
    return rest.strip(), ""


def _edit(text: str, section: str, key: str, value) -> str:
    lines = text.splitlines()
    val = json.dumps(value, ensure_ascii=False)
    cur, start = None, None
    for i, ln in enumerate(lines):
        st = ln.strip()
        if st.startswith("[") and _split_comment(st)[0].endswith("]") and "=" not in st.split("#")[0]:
            if cur == section:
                lines.insert(i, f"{key} = {val}")
                break
            cur = _split_comment(st)[0][1:-1]
            start = i if cur == section else start
        elif cur == section and "=" in st and st.split("=")[0].strip() == key:
            end = i  # an array can run over several lines: replace all of them
            while end < len(lines) - 1:
                try:
                    tomllib.loads("\n".join(lines[i : end + 1]))
                    break
                except tomllib.TOMLDecodeError:
                    end += 1
            comment = _split_comment(ln.split("=", 1)[1])[1] if end == i else ""
            lines[i : end + 1] = [f"{key} = {val}" + (f"  {comment}" if comment else "")]
            break
    else:
        if start is None:
            lines += ["", f"[{section}]"]
        lines.append(f"{key} = {val}")
    return "\n".join(lines) + "\n"


def set_values(changes) -> None:
    """Change [(section, key, value)] in config.toml, keeping comments. The result is parsed and compared before the
    file is swapped in, so a bad edit can't leave you with a config that doesn't load."""
    path = ROOT / "config.toml"
    with _write_lock:
        text = (path if path.exists() else ROOT / "config.example.toml").read_text(encoding="utf-8")
        want = tomllib.loads(text)
        for section, key, value in changes:
            text = _edit(text, section, key, value)
            want.setdefault(section, {})[key] = value
        if tomllib.loads(text) != want:
            raise ValueError("Couldn't edit config.toml safely, so nothing was changed")
        tmp = path.with_name("config.tmp.toml")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)


def set_value(section: str, key: str, value) -> None:
    set_values([(section, key, value)])


# ---- What the Settings page can change in config.toml: the list of fields, checking a value, and testing a connection.
# (group id, title, blurb, [(section, key, label, kind, hint)])
# kinds: secret, text, url, number:min:max, bool, list, choice:a|b|c
GROUPS = [
    (
        "carmen",
        "Carmen",
        "Assignments and due dates.",
        [
            ("carmen", "ics_url", "Calendar feed link", "secret", "Carmen > Calendar > Calendar Feed. Ends in .ics"),
            (
                "carmen",
                "api_token",
                "Access token",
                "secret",
                "Optional. Account > Settings > New Access Token. Gives the full to-do list",
            ),
            ("carmen", "days_ahead", "Days ahead to show", "number:1:180", ""),
        ],
    ),
    (
        "notion",
        "Notion",
        "Two-way tasks.",
        [
            (
                "notion",
                "token",
                "Integration secret",
                "secret",
                "notion.so/my-integrations. Starts with ntn_ or secret_",
            ),
            (
                "notion",
                "database_id",
                "Tasks database",
                "secret",
                "Paste the database's link or its ID, and connect the integration to it",
            ),
            ("notion", "title_prop", "Name column", "text", ""),
            ("notion", "date_prop", "Due date column", "text", ""),
            ("notion", "status_prop", "Status column", "text", ""),
        ],
    ),
    (
        "google",
        "Google",
        "Calendar and Gmail, read only.",
        [
            ("google", "calendar_days_ahead", "Calendar days ahead", "number:1:60", ""),
            ("google", "gmail_query", "Which emails to check", "text", "Same search words as Gmail"),
        ],
    ),
    (
        "reddit",
        "Reddit and news",
        "The Breaking tab.",
        [
            (
                "breaking",
                "reddit_client_id",
                "Reddit app ID",
                "secret",
                'reddit.com/prefs/apps, type "script". Optional',
            ),
            ("breaking", "reddit_client_secret", "Reddit app secret", "secret", ""),
            ("breaking", "subreddits", "Subreddits", "list", "Separate with commas"),
            ("breaking", "topics", "Topics to follow", "list", "Separate with commas"),
        ],
    ),
    (
        "alerts",
        "Alerts",
        "Where and when you get pinged.",
        [
            ("alerts", "hermes_chat", "Send through the Hermes bot", "choice:|discord|telegram", ""),
            (
                "alerts",
                "ntfy_topic",
                "ntfy topic",
                "secret",
                "Optional phone push. Use a long random name: anyone who knows it can read your alerts",
            ),
            ("alerts", "toast", "Windows notifications", "bool", ""),
            ("alerts", "quiet_hours", "Quiet hours", "hours", "Like 23:30-07:30. Empty = never quiet"),
            ("alerts", "move_pct", "Alert when a stock moves (%)", "number:0.5:50", ""),
            ("alerts", "calendar_minutes", "Minutes before an event", "number:0:240", ""),
            (
                "server",
                "public_url",
                "Your Tailscale address",
                "url",
                "Used for links in alerts. Like https://<pc>.<tailnet>.ts.net/hermes",
            ),
        ],
    ),
    (
        "agent",
        "Agent",
        "What runs on its own.",
        [
            ("autopilot", "enabled", "Autopilot", "bool", ""),
            (
                "autopilot",
                "mode",
                "Autopilot may",
                "choice:act|suggest",
                "act = does things (with Undo), suggest = only proposes",
            ),
            ("brief", "enabled", "Daily brief", "bool", ""),
            (
                "ai",
                "claude_fallback",
                "Use Claude when the local model is off",
                "bool",
                "Costs money. Off = skip until the model is back",
            ),
            (
                "invest",
                "sec_user_agent",
                "SEC contact",
                "text",
                "Your name and email. The SEC asks for it before it serves filings",
            ),
        ],
    ),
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
        m = re.search(
            r"[0-9a-f]{32}", v.split("?")[0].replace("-", "").lower()
        )  # the part after ? is the view, not the database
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
    set_values(todo)


def test(what: str, cfg: dict) -> dict:
    """Really fetch from a source. Errors are put in plain words, since the raw ones can contain the private link."""
    import requests

    from . import sources

    run = {"carmen": sources.fetch_carmen, "notion": sources.fetch_notion, "google": sources.calendar}.get(what)
    if not run:
        raise ValueError("Nothing to test there")
    try:
        n = len(run(cfg) or [])
        return {"ok": True, "message": f"Works: {n} item{'' if n == 1 else 's'} found"}
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else 0
        why = {401: "the key was refused", 403: "no permission", 404: "not found, check the link or ID"}.get(
            code, f"error {code}"
        )
        return {"ok": False, "message": f"Didn't work: {why}"}
    except requests.RequestException:
        return {"ok": False, "message": "Couldn't reach it. Check the link and your internet"}
    except RuntimeError as e:  # the sources' own messages ("Notion 401: ...")
        return {"ok": False, "message": re.sub(r"https?://\S+", "(link)", str(e))[:200]}
    except Exception as e:
        return {"ok": False, "message": f"Didn't work ({type(e).__name__}). Is it filled in?"}


# ---- The Settings page: change config.toml (fields in agent/settings.py), test a connection, sign in to Google.
router = APIRouter()


def own_page(x_dash: str | None = Header(None), sec_fetch_site: str | None = Header(None)):
    """Only this dashboard's own pages (or a script sending X-Dash) may change settings, not another website you have open."""
    if x_dash != "1" and sec_fetch_site != "same-origin":
        raise HTTPException(403, "Open this from the dashboard")


class SettingIn(BaseModel):
    section: str
    key: str
    value: str | bool | int | float | list[str]


class ChangesIn(BaseModel):
    changes: list[SettingIn]


@router.get("/api/settings")
def get_settings():
    """Every field on the Settings page. Secrets come back as set / not set, never the value."""
    return {"groups": view(load())}


@router.post("/api/settings", dependencies=[Depends(own_page)])
def save_settings(body: ChangesIn | SettingIn):
    """{changes: [{section, key, value}]}, or a single one (the classic page)."""
    try:
        save([c.model_dump() for c in (body.changes if isinstance(body, ChangesIn) else [body])])
    except ValueError as e:
        raise HTTPException(400, str(e))
    loops.refresh_in_background()
    return {"ok": True, "groups": view(load())}


@router.post("/api/settings/test/{what}", dependencies=[Depends(own_page)])
def test_connection(what: str):
    try:
        return test(what, load())
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/setup")
def setup():
    """Which sources are connected (booleans only, never the values)."""
    from .sources import EXPIRED, TOKEN

    cfg = load()
    try:
        errors = json.loads((DATA / "snapshot.json").read_text(encoding="utf-8")).get("errors") or {}
    except (OSError, ValueError):
        errors = {}
    return {
        "google": TOKEN.exists(),
        "google_expired": EXPIRED in str(errors.get("calendar", "")),
        "google_creds": resolve(cfg["google"]["credentials_file"]).exists(),
        "carmen": bool(cfg["carmen"].get("ics_url") or cfg["carmen"].get("api_token")),
        "notion": bool(cfg["notion"].get("token") and cfg["notion"].get("database_id")),
        "google_auth": loops.STATUS["google_auth"],
    }


@router.post("/api/connect/google/credentials", dependencies=[Depends(own_page)])
def google_credentials(body: dict):
    if "installed" not in body and "web" not in body:
        raise HTTPException(400, "That isn't a Google OAuth client file")
    (SECRETS / "google_credentials.json").write_text(json.dumps(body))
    set_value("google", "credentials_file", "secrets/google_credentials.json")
    return {"ok": True}


@router.post("/api/connect/google", dependencies=[Depends(own_page)])
def google_connect():
    """Opens Google's sign-in in your browser; finishes in the background."""
    from . import sources

    def run():
        loops.STATUS["google_auth"] = "waiting"
        try:
            sources.get_creds(load(), interactive=True)
            loops.STATUS["google_auth"] = "ok"
            loops.do_refresh()
        except Exception as e:
            loops.STATUS["google_auth"] = f"error: {e}"[:200]

    threading.Thread(target=run, daemon=True).start()
    return {"ok": True}
