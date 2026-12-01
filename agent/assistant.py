"""The agent part: Claude answers, proposes actions, and the server carries out the safe ones.

Claude replies with plain text, optionally followed by a line `ACTIONS:` and a JSON list.
Allowed actions (only these run; everything touches your own task list, nothing external):
  {"type": "add_task", "title": "...", "due": "2026-11-26T17:00" | null, "priority": 1|2}
  {"type": "complete_task", "id": 12}
  {"type": "reschedule", "id": 12, "due": "2026-11-27T09:00"}
"""
import json
import re
from datetime import datetime

from . import brief, store
from .config import DATA

SUGGEST_FILE = DATA / "suggestions.json"

RULES = """You can change Vivaan's OWN task list (tasks tagged "mine #id"). Carmen/Notion/calendar items are read-only,
but you may add a "mine" task that helps with them (e.g. "Start HW 5 draft").
To act, end your reply with a line `ACTIONS:` followed by a JSON list on one line. Allowed:
{"type":"add_task","title":"...","due":"YYYY-MM-DDTHH:MM" or null,"priority":1 or 2}
{"type":"complete_task","id":N}
{"type":"reschedule","id":N,"due":"YYYY-MM-DDTHH:MM"}
Only act when he asks you to do something (add, plan, break down, move, finish). For plain questions, no ACTIONS line."""

ASK_SYSTEM = ("You are Vivaan's personal assistant living in his dashboard. You see his tasks, deadlines, calendar, "
              "email, markets and news. Be short, warm and direct. Plain text, no markdown headers. "
              "Put a date on any market or news info.\n\n" + RULES)

SUGGEST_PROMPT = """It is {now}. Look at Vivaan's dashboard and give 3 to 5 suggestions that would help him right now:
organization tips, what to do next, things that are about to slip, tasks worth splitting up, or habits to improve.
Return ONLY JSON: a list of objects {{"text": "one short sentence", "action": <one allowed action or null>}}.
At least 3 suggestions MUST include an action he can accept with one click, usually an add_task that
creates a concrete step with a sensible due time before the real deadline (e.g. "Start EWA 10 draft", due tomorrow 4pm).

{rules}

DATA:
{digest}"""


def _parse(text):
    m = re.search(r"\n?ACTIONS:\s*(\[.*\])\s*$", text, re.S)
    if not m:
        return text.strip(), []
    try:
        acts = json.loads(m.group(1))
    except json.JSONDecodeError:
        acts = []
    return text[:m.start()].strip(), [a for a in acts if isinstance(a, dict)]


def apply(action):
    """Run one allowed action. Returns a short human description."""
    t = action.get("type")
    if t == "add_task" and str(action.get("title", "")).strip():
        tid = store.add_task(action["title"], action.get("due"), action.get("priority", 2))
        return f"Added “{action['title']}”" + (f" (due {action['due'].replace('T', ' ')})" if action.get("due") else "")
    if t == "complete_task" and action.get("id"):
        store.set_done(int(action["id"]))
        return f"Completed task #{action['id']}"
    if t == "reschedule" and action.get("id") and action.get("due"):
        store.set_due(int(action["id"]), action["due"])
        return f"Moved task #{action['id']} to {action['due'].replace('T', ' ')}"
    raise ValueError(f"not allowed: {t}")


def ask(question, snap, history, cfg):
    now = datetime.now().strftime("%a %b %d %Y, %I:%M %p")
    past = "\n".join(f"{m['role']}: {m['content']}" for m in history[-6:])
    prompt = (f"It is {now}.\n\nDASHBOARD DATA:\n{brief.digest(snap)}\n\n"
              f"CONVERSATION SO FAR:\n{past}\n\nuser: {question}")
    model = cfg.get("claude", {}).get("model") or cfg.get("brief", {}).get("model", "haiku")
    reply, actions = _parse(brief._run_claude(brief._claude_cmd(), model, prompt, system=ASK_SYSTEM))
    done = []
    for a in actions:
        try:
            done.append(apply(a))
        except Exception as e:
            done.append(f"Skipped: {e}")
    return {"reply": reply, "done": done}


def suggestions(snap, cfg, force=False):
    """Cached; regenerated at most every 3 hours unless forced."""
    try:
        cached = json.loads(SUGGEST_FILE.read_text(encoding="utf-8"))
        age = (datetime.now() - datetime.fromisoformat(cached["at"])).total_seconds() / 3600
        if not force and age < 3:
            return cached
    except Exception:
        cached = None
    prompt = SUGGEST_PROMPT.format(now=datetime.now().strftime("%a %b %d %Y, %I:%M %p"),
                                   rules=RULES, digest=brief.digest(snap))
    model = cfg.get("brief", {}).get("model", "haiku")
    raw = brief._run_claude(brief._claude_cmd(), model, prompt, system="Return only valid JSON.")
    m = re.search(r"\[.*\]", raw, re.S)
    items = json.loads(m.group(0)) if m else []
    out = {"at": datetime.now().isoformat(timespec="seconds"),
           "items": [i for i in items if isinstance(i, dict) and i.get("text")][:5]}
    SUGGEST_FILE.write_text(json.dumps(out), encoding="utf-8")
    return out
