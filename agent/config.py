"""Paths, config.toml and .env.

Keys and private links live in .env, everything else in config.toml; git ignores both. load() merges them fresh every
time, so edits apply without a restart, and set_values() changes single lines in place so your comments survive. The Settings page's fields, their checks and its routes live here too.
"""

import json
import os
import re
import threading
import tomllib
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from . import loops

# --- Paths and config.toml ---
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
        cfg = tomllib.load(f)
    env = read_env()
    for section, key in secret_fields():
        if v := env.get(env_name(section, key)):
            cfg.setdefault(section, {})[key] = v
    return cfg


# --- .env: keys and private links ---
def secret_fields() -> list[tuple[str, str]]:
    return [f for f, kind in FIELDS.items() if kind == "secret"]


def env_name(section: str, key: str) -> str:
    """("notion", "token") -> DASH_NOTION_TOKEN"""
    return f"DASH_{section}_{key}".upper()


def read_env() -> dict:
    try:
        lines = (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return {}
    out = {}
    for ln in lines:
        name, eq, rest = ln.strip().partition("=")
        if not eq or name.startswith("#"):
            continue
        rest = rest.strip()
        if rest[:1] in ('"', "'"):
            v = _split_comment(rest)[0]
            try:
                v = json.loads(v)
            except ValueError:
                v = v.strip(v[0])
        else:
            v = re.split(r"\s#", rest)[0].strip()  # a # inside a link is part of it
        out[name.strip()] = str(v)
    return out


def _env_text(values: dict) -> str:
    """.env with these values changed: other lines stay, an empty value removes its line."""
    path = ROOT / ".env"
    if path.exists():
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    else:
        lines = ["# Keys and private links, written by the Settings page. Git ignores this file: never commit it."]
    left = dict(values)
    out = []
    for ln in lines:
        name = ln.split("=", 1)[0].strip()
        if name not in values:
            out.append(ln)
        elif left.get(name):
            out.append(f"{name}={json.dumps(left.pop(name), ensure_ascii=False)}")
    out += [f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in left.items() if v]
    return "\n".join(out) + "\n"


def _swap(path: Path, text: str) -> None:
    tmp = path.with_name(f"{path.stem}.tmp{path.suffix}")  # both names are in .gitignore
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def move_secrets() -> int:
    """Older setups kept keys in config.toml. Move them to .env (runs when the server starts); returns how many."""
    path = ROOT / "config.toml"
    if not path.exists():
        return 0
    cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    env = read_env()
    found = [(s, k, cfg.get(s, {}).get(k)) for s, k in secret_fields() if cfg.get(s, {}).get(k)]
    if found:
        set_values([(s, k, env.get(env_name(s, k)) or v) for s, k, v in found])
    return len(found)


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
    """Change [(section, key, value)]: secrets go to .env, the rest to config.toml, keeping comments. The result is
    parsed and compared before the files are swapped in, so a bad edit can't leave you with a config that doesn't load."""
    path = ROOT / "config.toml"
    with _write_lock:
        text = old = (path if path.exists() else ROOT / "config.example.toml").read_text(encoding="utf-8")
        want = tomllib.loads(text)
        env = {}
        for section, key, value in changes:
            if FIELDS.get((section, key)) == "secret":
                env[env_name(section, key)] = str(value or "")
                if not want.get(section, {}).get(key):
                    continue
                value = ""  # drop the old copy from config.toml
            text = _edit(text, section, key, value)
            want.setdefault(section, {})[key] = value
        if tomllib.loads(text) != want:
            raise ValueError("Couldn't edit config.toml safely, so nothing was changed")
        if env:  # first, so a key is never in neither file
            _swap(ROOT / ".env", _env_text(env))
        if text != old or not path.exists():
            _swap(path, text)


def set_value(section: str, key: str, value) -> None:
    set_values([(section, key, value)])


# --- Settings page fields ---
# (group id, title, blurb, [(section, key, label, kind, hint)])
# kinds: secret, text, url, number:min:max, bool, list, choice:a|b|c
GROUPS = [
    (
        "you",
        "About you",
        "The AI uses this to decide what matters to you.",
        [
            ("you", "name", "Your name", "text", "Shown in the greeting and used by the AI"),
            (
                "you",
                "about",
                "A line about you",
                "text",
                "Like: engineering student at Ohio State who invests and follows tech and space news",
            ),
        ],
    ),
    (
        "models",
        "Models",
        "The AI behind the brief, ideas, email check, news scoring and autopilot.",
        [
            (
                "basalt",
                "url",
                "Local model address",
                "url",
                "Any OpenAI-style server: Basalt, llama.cpp, LM Studio (http://127.0.0.1:1234), Ollama (http://127.0.0.1:11434)",
            ),
            ("basalt", "api_key", "Local model key", "secret", "Only if your server asks for one"),
            ("cloud", "enabled", "Use a cloud model when the local one is off", "bool", "Costs money per call"),
            (
                "cloud",
                "url",
                "Cloud model address",
                "url",
                "OpenAI-style base URL, like https://api.openai.com/v1 or https://openrouter.ai/api/v1",
            ),
            ("cloud", "api_key", "Cloud model key", "secret", "From your provider's dashboard"),
            ("cloud", "model", "Cloud model name", "text", "Like gpt-5-mini or anthropic/claude-haiku-4.5"),
            (
                "ai",
                "claude_fallback",
                "Use Claude Code when no model is up",
                "bool",
                "Runs `claude -p` on this PC. Costs money. Off = skip until a model is back",
            ),
        ],
    ),
    (
        "ical",
        "Calendars",
        "Paste an iCal link. Canvas assignments go to To do, everything else shows as events.",
        [
            ("ical", "canvas", "Canvas link", "secret", "In Canvas: Calendar > Calendar Feed"),
            (
                "ical",
                "calendar",
                "Your calendar's link",
                "secret",
                "Google: Settings > your calendar > Secret address in iCal format. iCloud: share it as a public calendar",
            ),
            ("ical", "calendar_2", "Another calendar's link", "secret", "Optional"),
            ("ical", "days_ahead", "Days of assignments to show", "number:1:180", ""),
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
                "choice:quiet|suggest|act",
                "quiet = a fresh brief when you come back, nothing else. suggest = proposes ideas. act = does things (with Undo)",
            ),
            ("brief", "enabled", "Daily brief", "bool", ""),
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
DEFAULTS = {
    ("autopilot", "enabled"): False,
    ("autopilot", "mode"): "quiet",
    ("ical", "days_ahead"): 21,
    ("ai", "claude_fallback"): False,
    ("cloud", "enabled"): False,
}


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
        raise ValueError("Must start with http:// or https://")
    if (section, key) == ("cloud", "url") and v and not v.startswith("https://"):
        raise ValueError("A cloud model needs https://, so your key isn't sent in the clear")
    if section == "ical" and v:
        v = re.sub(r"^webcal://", "https://", v)
        if not re.fullmatch(r"https://[^\s/]+/\S+", v):
            raise ValueError("Should start with https:// or webcal://")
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


def _test_models(cfg: dict) -> dict:
    """Ask each configured model server which models it has. Says which one the dashboard would use."""
    from . import llm

    found = llm.find(cfg, fresh=True)
    parts = [f"Local: {found['label']} is up" if found else "Local: nothing answers at that address"]
    c = cfg.get("cloud", {})
    if c.get("url"):
        ms = llm._models(re.sub(r"/v1/?$", "", c["url"].rstrip("/")), c.get("api_key"), timeout=8)
        if ms is None:
            parts.append("Cloud: refused or unreachable, check the address and key")
        elif c.get("model") and c["model"] not in {m for m, _ in ms}:
            parts.append(f"Cloud: connected, but it has no model called {c['model']}")
        else:
            parts.append("Cloud: connected" + ("" if c.get("enabled") else " (switched off)"))
    return {"ok": bool(found or (c.get("enabled") and llm.cloud(cfg))), "message": ". ".join(parts)}


def me(cfg: dict | None = None) -> dict:
    """{"name", "about"} from [you], for prompts. Braces are dropped so a prompt's .format() can't trip on them."""
    y = (cfg if cfg is not None else load()).get("you", {})
    name = re.sub(r"[{}]", "", str(y.get("name") or "")).strip() or "the user"
    about = re.sub(r"[{}]", "", str(y.get("about") or "")).strip() or "no details given"
    return {"name": name, "about": about}


def personal(text: str, cfg: dict | None = None) -> str:
    """Fill {name} and {about} in a prompt. Other {fields} are left for .format()."""
    m = me(cfg)
    return text.replace("{name}", m["name"]).replace("{about}", m["about"])


def test(what: str, cfg: dict) -> dict:
    """Really fetch from a source. Errors are put in plain words, since the raw ones can contain the private link."""
    import requests

    from . import sources

    if what == "models":
        return _test_models(cfg)
    if what == "ical":
        items, errors = sources.fetch_ical(cfg)
        n = sum(x["source"] == "canvas" for x in items)
        if errors:
            return {"ok": False, "message": "; ".join(errors).capitalize()}
        return {"ok": True, "message": f"Works: {n} assignments and {len(items) - n} events coming up"}
    run = {"notion": sources.fetch_notion, "google": sources.calendar}.get(what)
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


# --- Routes ---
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
    from . import llm, sources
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
        "ical": bool(sources.ical_links(cfg)),
        "notion": bool(cfg["notion"].get("token") and cfg["notion"].get("database_id")),
        "google_auth": loops.STATUS["google_auth"],
        "name": (cfg.get("you", {}).get("name") or "").strip(),
        "model": bool(llm.find(cfg)),
        "cloud": bool(llm.cloud(cfg)),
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
