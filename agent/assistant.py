"""Today's ask box and the Ideas card: the model answers or suggests, and the server carries out the safe actions.

The model replies with plain text, optionally followed by a line `ACTIONS:` and a JSON list.
Allowed actions (only these run; everything touches your own task list, nothing external):
  {"type": "add_task", "title": "...", "due": "2026-11-26T17:00" | null, "priority": 1|2}
  {"type": "complete_task", "id": 12}
  {"type": "reschedule", "id": 12, "due": "2026-11-27T09:00"}
"""

import json
import re
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import brief, llm, refresh, tasks
from .config import DATA, load
from .llm import json_list

# ---- Today's ask box and the Ideas card: the model answers or suggests, and the server carries out the safe actions.
SUGGEST_FILE = DATA / "suggestions.json"

RULES = """You can change Vivaan's OWN task list (tasks tagged "mine #id"). Carmen/Notion/calendar items are read-only,
but you may add a "mine" task that helps with them (e.g. "Start HW 5 draft").
To act, end your reply with a line `ACTIONS:` followed by a JSON list on one line. Allowed:
{"type":"add_task","title":"...","due":"YYYY-MM-DDTHH:MM" or null,"priority":1 or 2}
{"type":"complete_task","id":N}
{"type":"reschedule","id":N,"due":"YYYY-MM-DDTHH:MM"}
Only act when he asks you to do something (add, plan, break down, move, finish). For plain questions, no ACTIONS line."""

ASK_SYSTEM = (
    "You are Vivaan's personal assistant living in his dashboard. You see his tasks, deadlines, calendar, "
    "email, markets and news. Be short, warm and direct. Plain text, no markdown headers. "
    "Put a date on any market or news info.\n\n" + RULES
)

SUGGEST_PROMPT = """It is {now}. Look at Vivaan's dashboard and give 3 to 5 ideas that would help him right now:
what to do next, things about to slip, work worth splitting up, a smarter order for the week, or a habit to improve.
Return ONLY a JSON list. Each item:
{{"title": "2 to 5 words", "text": "one short sentence with the why (name the task and the day/time)",
  "kind": "next" | "plan" | "risk" | "habit" | "market", "action": <one allowed action or null>}}
kind: next = do this now, plan = schedule or split work, risk = something about to slip, habit = a better routine,
market = only if a market move matters to him.
At least 3 items MUST include an action he can accept with one click, usually an add_task that
creates a concrete step with a sensible due time before the real deadline (e.g. "Start EWA 10 draft", due tomorrow 4pm).

{rules}

DATA:
{digest}"""

KINDS = {"next", "plan", "risk", "habit", "market"}


def _parse(text):
    m = re.search(r"\n?ACTIONS:\s*(\[.*\])\s*$", text, re.S)
    if not m:
        return text.strip(), []
    try:
        acts = json.loads(m.group(1))
    except json.JSONDecodeError:
        acts = []
    return text[: m.start()].strip(), [a for a in acts if isinstance(a, dict)]


def add_task(title, due=None, priority=2):
    """New tasks go to Notion when it's connected (that's where Vivaan keeps them), else the local list.
    Returns where it went: "notion" or "mine"."""
    cfg = load()
    n = cfg.get("notion", {})
    if n.get("token") and n.get("database_id"):
        from . import sources

        sources.create(cfg, title, due, "High" if priority == 1 else None)
        import threading

        threading.Thread(target=refresh.refresh_tasks, daemon=True).start()  # shows up on the page in ~2s
        return "notion"
    tasks.add_task(title, due, priority)
    return "mine"


def apply(action):
    """Run one allowed action. Returns a short human description."""
    t = action.get("type")
    if t == "add_task" and str(action.get("title", "")).strip():
        where = add_task(action["title"], action.get("due"), action.get("priority", 2))
        return (
            f"Added “{action['title']}”"
            + (" to Notion" if where == "notion" else "")
            + (f" (due {action['due'].replace('T', ' ')})" if action.get("due") else "")
        )
    if t == "complete_task" and action.get("id"):
        tasks.set_done(int(action["id"]))
        return f"Completed task #{action['id']}"
    if t == "reschedule" and action.get("id") and action.get("due"):
        tasks.set_due(int(action["id"]), action["due"])
        return f"Moved task #{action['id']} to {action['due'].replace('T', ' ')}"
    raise ValueError(f"not allowed: {t}")


def ask(question, snap, history, cfg):
    now = datetime.now().strftime("%a %b %d %Y, %I:%M %p")
    past = "\n".join(f"{m['role']}: {m['content']}" for m in history[-6:])
    prompt = (
        f"It is {now}.\n\nDASHBOARD DATA:\n{brief.digest(snap)}\n\nCONVERSATION SO FAR:\n{past}\n\nuser: {question}"
    )
    reply, actions = _parse(llm.small(prompt, cfg, system=ASK_SYSTEM)[0])
    done = []
    for a in actions:
        try:
            done.append(apply(a))
        except Exception as e:
            done.append(f"Skipped: {e}")
    return {"reply": reply, "done": done}


def _valid_action(a):
    """Small local models sometimes invent actions: keep only well-formed allowed ones."""
    if not isinstance(a, dict):
        return None
    t = a.get("type")
    if t == "add_task" and str(a.get("title", "")).strip():
        due = a.get("due")
        if due and not re.match(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?", str(due)):
            due = None
        return {
            "type": "add_task",
            "title": str(a["title"]).strip()[:120],
            "due": due,
            "priority": 1 if a.get("priority") == 1 else 2,
        }
    if t in ("complete_task", "reschedule") and str(a.get("id", "")).isdigit():
        if t == "reschedule" and not a.get("due"):
            return None
        return {**a, "id": int(a["id"])}
    return None


def _clean(items):
    out = []
    for i in items:
        if not isinstance(i, dict) or not str(i.get("text", "")).strip():
            continue
        action = _valid_action(i.get("action"))
        kind = i.get("kind") if i.get("kind") in KINDS else ("plan" if action else "next")
        out.append(
            {
                "title": str(i.get("title") or "").strip()[:60],
                "text": str(i["text"]).strip(),
                "kind": kind,
                "action": action,
            }
        )
    return out[:5]


def _local(cfg):
    """(llm, model_info) when a local model is up, else None."""
    client = llm.client(cfg, timeout=180)
    if not client:
        return None
    try:
        loaded = client.model_info()
    except Exception:
        return None
    return (client, loaded[0]) if loaded else None


def suggestions(snap, cfg, force=False, engine=None):
    """Cached; regenerated at most every 3 hours unless forced.
    engine: "local" (default: Basalt; Claude only if [ai] claude_fallback) or "claude" (tests / explicit calls only)."""
    engine = engine or "local"
    try:
        cached = json.loads(SUGGEST_FILE.read_text(encoding="utf-8"))
        age = (datetime.now() - datetime.fromisoformat(cached["at"])).total_seconds() / 3600
        by_claude = (cached.get("source") or {}).get("engine") == "claude"
        if not force and age < 3 and not (by_claude and engine == "local"):  # old Claude ideas get redone locally
            return cached
    except Exception:
        cached = None
    prompt = SUGGEST_PROMPT.format(
        now=datetime.now().strftime("%a %b %d %Y, %I:%M %p"), rules=RULES, digest=brief.digest(snap)
    )
    items, source, note = [], None, ""
    if engine != "claude":
        got = _local(cfg)
        if got:
            client, info = got
            try:
                msg = client.complete(
                    [
                        {"role": "system", "content": "Return only a valid JSON list. No prose, no markdown."},
                        {"role": "user", "content": prompt},
                    ]
                )
                items = _clean(json_list(msg.get("content")))
                source = {"engine": "local", "model": info["label"], "secs": client.last_stats.get("secs")}
            except Exception as e:
                note = f"Local model failed ({str(e)[:80]})."
        else:
            note = "Local model is off."
    if not items and engine != "claude" and not llm.fallback(cfg):
        # local only: keep the last ideas up instead of spending a Claude call
        return {**(cached or {"items": [], "source": None}), "note": note + " Showing the last ideas."}
    if not items:
        model = cfg.get("brief", {}).get("model", "haiku")
        raw = llm.run(llm.find_exe(), model, prompt, system="Return only valid JSON.")
        items = _clean(json_list(raw))
        source = {"engine": "claude", "model": f"Claude {model.title()}"}
    if not items and cached and cached.get("items"):
        # a reply we couldn't read: keep showing the last good ideas rather than an empty card
        return {**cached, "note": "Couldn't read new ideas, showing the earlier ones. Try ↻ again."}
    out = {"at": datetime.now().isoformat(timespec="seconds"), "items": items, "source": source, "note": note}
    SUGGEST_FILE.write_text(json.dumps(out), encoding="utf-8")
    return out


# ---- Ideas card and the ask box (agent/assistant.py): suggestions, accepting one, and asking a question.
router = APIRouter()


@router.get("/api/suggestions")
def api_suggestions(force: bool = False):
    """Ideas card. Always the local model (Basalt); if it's off, the last ideas stay up."""
    try:
        return suggestions(refresh.live_snapshot(), load(), force=force)
    except Exception as e:
        raise HTTPException(502, str(e)[:300])


@router.post("/api/action")
def action(a: dict):
    """Accept one suggestion (same allowed actions as the ask box)."""
    try:
        return {"done": apply(a)}
    except Exception as e:
        raise HTTPException(400, str(e))


class AskIn(BaseModel):
    question: str
    history: list[dict] = []


@router.post("/api/ask")
def api_ask(a: AskIn):
    """Ask the local model about your dashboard; it can also add, complete or reschedule your own tasks."""
    if not a.question.strip():
        raise HTTPException(400, "empty question")
    try:
        return ask(a.question, refresh.live_snapshot(), a.history, load())
    except Exception as e:
        raise HTTPException(502, str(e)[:300])
