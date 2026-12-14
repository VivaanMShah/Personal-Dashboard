"""The Today brief: a ~150-word digest written by your local model (see llm/jobs.py).

Cheap by design:
- Python collects everything; the model only sees a ~1.5k token digest of titles (digest()).
- Skipped if nothing changed since the last brief (hash check), during quiet hours, and if the
  last brief is under `min_hours` old. When the local model is off, the last brief stays up.
"""
import hashlib
import json
from datetime import datetime

from .config import DATA

STATE = DATA / "brief_state.json"

PROMPT = """It is {now}. From the data below, write at most 150 words in this exact format:

TODAY:
- 3 bullets, the most urgent things to do, deadlines first, as "<task> (<course>) — due <day> <time>"
EMAIL:
- 1-3 bullets, only emails that need a reply or action. "- Nothing urgent" if none.
MARKET (as of <date>):
- 2 bullets on what moved (with % changes) and the likely reason from the headlines
WORLD:
- 2 bullets on the biggest stories

Each section header on its own line, every line under it starts with "- ". One idea per bullet, under 25 words.
No markdown bold or headers. Be direct. No filler.

DATA:
{digest}"""


def _fmt_due(d):
    """ISO due (often UTC from Carmen) -> local 'YYYY-MM-DD HH:MM' so Claude doesn't report UTC times."""
    if not d:
        return ""
    if len(str(d)) <= 10:  # date only
        return str(d)
    try:
        t = datetime.fromisoformat(str(d).replace("Z", "+00:00"))
        if t.tzinfo:
            t = t.astimezone().replace(tzinfo=None)
        return t.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(d)[:16].replace("T", " ")


def digest(snap):
    L = ["# tasks"]
    for t in snap["tasks"][:25]:
        extra = t.get("course") or ""
        tag = f"mine #{t['id']}" if t['source'] == 'mine' else t['source']
        L.append(f"- [{tag}] {t['title']} | due {_fmt_due(t.get('due')) or 'none'} {extra}".rstrip())
    L.append("# email")
    for e in snap["email"][:15]:
        L.append(f"- {e.get('from','')}: {e['title']} — {e.get('snippet','')[:80]}")
    L.append("# market (daily % change)")
    L.append(", ".join(f"{q['name']} {q['change_pct']:+.2f}%" for q in snap["market"]))
    L.append("# market headlines")
    L += [f"- {n['title']}" for n in snap["news_market"][:15]]
    L.append("# world headlines")
    L += [f"- {n['title']}" for n in snap["news_world"][:15]]
    return "\n".join(L)


def _load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def maybe_brief(snap, cfg, force=False):
    b = cfg.get("brief", {})
    state = _load_state()
    prev = {"text": state.get("text"), "at": state.get("at"), "by": state.get("by"), "skipped": None}
    if not b.get("enabled", True):
        return {**prev, "skipped": "disabled"}

    if not any(snap.get(k) for k in ("tasks", "email", "market", "news_market", "news_world")):
        return {**prev, "skipped": "no data"}  # every source failed: nothing to brief, don't spend a call

    d = digest(snap)
    h = hashlib.sha1(d.encode()).hexdigest()
    now = datetime.now()
    if not force:
        q = b.get("quiet_hours", [1, 7])
        if q[0] <= now.hour < q[1]:
            return {**prev, "skipped": "quiet hours"}
        if state.get("hash") == h:
            return {**prev, "skipped": "no changes"}
        if state.get("at"):
            age = (now - datetime.fromisoformat(state["at"])).total_seconds() / 3600
            if age < b.get("min_hours", 2):
                return {**prev, "skipped": f"last brief {age:.1f}h ago"}

    from .llm import jobs
    try:  # your local model writes it; when it's off the last brief stays up
        text, by = jobs.small(PROMPT.format(now=now.strftime("%a %b %d %Y, %I:%M %p"), digest=d), cfg)
    except jobs.LocalOff:
        return {**prev, "by": state.get("by"), "skipped": "local model off"}
    state = {"text": text, "at": now.isoformat(timespec="seconds"), "hash": h, "digest_chars": len(d), "by": by}
    STATE.write_text(json.dumps(state))
    return {"text": text, "at": state["at"], "by": by, "skipped": None}

