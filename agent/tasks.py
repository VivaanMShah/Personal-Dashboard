"""Your own tasks, kept in SQLite (data/tasks.db), plus the routes for the Tasks card: adding, finishing and undoing
tasks, hiding Canvas or Notion items you've already handed in, and editing Notion tasks.
"""

import re
import sqlite3
from datetime import datetime
from html import escape

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import refresh, sources
from .config import DATA, load

# --- Storage ---
DB = DATA / "tasks.db"


def _conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute(
        """CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            due TEXT,
            priority INTEGER DEFAULT 2,
            done INTEGER DEFAULT 0,
            created TEXT,
            completed TEXT)"""
    )
    return c


def _dconn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS dismissed (key TEXT PRIMARY KEY, title TEXT, at TEXT)")
    return c


def task_key(t) -> str:
    """Stable id for a Canvas/Notion item (they have no id we can rely on)."""
    return f"{t.get('source', '')}|{t.get('title', '')}|{(t.get('due') or '')[:16]}"


def dismiss(key, title=""):
    """Mark an external item as handed in: it stops showing until you undo."""
    with _dconn() as c:
        c.execute(
            "INSERT OR REPLACE INTO dismissed (key, title, at) VALUES (?, ?, ?)",
            (key, title, datetime.now().isoformat(timespec="seconds")),
        )


def undismiss(key):
    with _dconn() as c:
        c.execute("DELETE FROM dismissed WHERE key = ?", (key,))


def dismissed_keys() -> set:
    with _dconn() as c:
        return {r["key"] for r in c.execute("SELECT key FROM dismissed")}


def dismissed_today() -> int:
    with _dconn() as c:
        return c.execute(
            "SELECT COUNT(*) FROM dismissed WHERE at >= ?", (datetime.now().date().isoformat(),)
        ).fetchone()[0]


def list_tasks(include_done=False):
    with _conn() as c:
        q = "SELECT * FROM tasks"
        if not include_done:
            q += " WHERE done = 0"
        q += " ORDER BY done, due IS NULL, due, priority"
        return [dict(r) for r in c.execute(q)]


def add_task(title, due=None, priority=2):
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO tasks (title, due, priority, created) VALUES (?, ?, ?, ?)",
            (title.strip(), due or None, int(priority), datetime.now().isoformat(timespec="seconds")),
        )
        return cur.lastrowid


def set_done(task_id, done=True):
    with _conn() as c:
        c.execute(
            "UPDATE tasks SET done = ?, completed = ? WHERE id = ?",
            (1 if done else 0, datetime.now().isoformat(timespec="seconds") if done else None, task_id),
        )


def delete_task(task_id):
    with _conn() as c:
        c.execute("DELETE FROM tasks WHERE id = ?", (task_id,))


def set_due(task_id, due):
    with _conn() as c:
        c.execute("UPDATE tasks SET due = ? WHERE id = ?", (due or None, task_id))


def update_task(task_id, **fields) -> bool:
    """Change any of title, due, priority. False when there's no such task."""
    fields = {k: v for k, v in fields.items() if k in ("title", "due", "priority")}
    if not fields:
        return True
    with _conn() as c:
        sets = ", ".join(f"{k} = ?" for k in fields)
        return c.execute(f"UPDATE tasks SET {sets} WHERE id = ?", (*fields.values(), task_id)).rowcount > 0


def finished(limit=20):
    """Your own finished tasks, newest first (the Done view)."""
    with _conn() as c:
        q = "SELECT * FROM tasks WHERE done = 1 ORDER BY completed DESC LIMIT ?"
        return [{**dict(r), "source": "mine"} for r in c.execute(q, (limit,))]


def done_today():
    """Tasks you finished today (for the progress ring)."""
    today = datetime.now().date().isoformat()
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM tasks WHERE done = 1 AND completed >= ?", (today,)).fetchone()[0]


# --- Routes ---
router = APIRouter()


class DismissIn(BaseModel):
    key: str
    title: str = ""


@router.post("/api/tasks/dismiss")
def api_dismiss(d: DismissIn):
    """Mark a Canvas/Notion item as submitted (the calendar feed can't tell us)."""
    dismiss(d.key, d.title)
    return {"ok": True}


@router.post("/api/tasks/undismiss")
def api_undismiss(d: DismissIn):
    undismiss(d.key)
    return {"ok": True}


class TaskIn(BaseModel):
    title: str
    due: str | None = None
    priority: int = 2


@router.post("/api/tasks")
def add(t: TaskIn):
    if not t.title.strip():
        raise HTTPException(400, "empty title")
    return {"id": add_task(t.title, t.due, t.priority)}


@router.get("/api/tasks/done")
def done_list():
    return {"tasks": finished()}


DUE = r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?"


@router.patch("/api/tasks/{task_id}")
def edit(task_id: int, body: dict):
    """Edit one of your own tasks: any of title, due (YYYY-MM-DD[THH:MM] or null), priority (1 high, 2 normal)."""
    f = {}
    if "title" in body:
        f["title"] = str(body["title"] or "").strip()
        if not f["title"]:
            raise HTTPException(400, "empty title")
    if "due" in body:
        f["due"] = body["due"] or None
        if f["due"] and not re.fullmatch(DUE, str(f["due"])):
            raise HTTPException(400, "due looks like 2026-12-05 or 2026-12-05T17:00")
    if "priority" in body:
        f["priority"] = 1 if body["priority"] == 1 else 2
    if not update_task(task_id, **f):
        raise HTTPException(404, "no such task")
    return {"ok": True}


@router.post("/api/tasks/{task_id}/done")
def done(task_id: int):
    set_done(task_id, True)
    return {"ok": True}


@router.post("/api/tasks/{task_id}/undo")
def undo(task_id: int):
    set_done(task_id, False)
    return {"ok": True}


@router.delete("/api/tasks/{task_id}")
def delete(task_id: int):
    delete_task(task_id)
    return {"ok": True}


def _notion_call(fn, *a):
    """Run a Notion helper with the current config; its errors become 400 (setup) / 502 (Notion said no)."""
    try:
        return fn(load(), *a)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"Notion: {e}"[:300])


def _resync_tasks():
    """Pull tasks again right away so a Notion change shows on the page in a second or two."""
    try:
        refresh.refresh_tasks()
    except Exception:
        pass


def _check_page_id(page_id):
    if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", page_id):
        raise HTTPException(400, "bad page id")


@router.get("/api/notion/meta")
def notion_meta():
    n = load().get("notion", {})
    if not (n.get("token") and n.get("database_id")):
        return {"enabled": False}
    return {"enabled": True, **_notion_call(sources.meta)}


class NotionTaskIn(BaseModel):
    title: str
    due: str | None = None
    priority: str | None = None
    type: str | None = None


@router.post("/api/notion/tasks")
def notion_add(t: NotionTaskIn):
    if not t.title.strip():
        raise HTTPException(400, "empty title")
    page = _notion_call(sources.create, t.title, t.due, t.priority, t.type)
    _resync_tasks()
    return page


@router.patch("/api/notion/tasks/{page_id}")
def notion_edit(page_id: str, body: dict):
    """Edit a Notion task from the timeline: any of title, due (YYYY-MM-DD[THH:MM] or null), status, priority, type."""
    _check_page_id(page_id)
    due = body.get("due", ...)
    if due not in (..., None) and not re.fullmatch(DUE, str(due)):
        raise HTTPException(400, "due looks like 2026-12-05 or 2026-12-05T17:00")
    _notion_call(
        sources.update,
        page_id,
        body.get("title"),
        due,
        body.get("status"),
        body.get("priority", ...),
        body.get("type", ...),
    )
    _resync_tasks()
    return {"ok": True}


class NotionStatusIn(BaseModel):
    status: str | None = None  # None = the database's "done" status


@router.post("/api/notion/tasks/{page_id}/status")
def notion_status(page_id: str, s: NotionStatusIn):
    _check_page_id(page_id)
    status = s.status or _notion_call(sources.done_status)
    _notion_call(sources.set_status, page_id, status)
    _resync_tasks()
    return {"ok": True, "status": status}


def mark_task(t: dict, undo=False) -> str:
    """Submitted/done for any task kind. Returns the verb shown to you."""
    src = t.get("source")
    if src == "mine" and t.get("id"):
        set_done(int(t["id"]), not undo)
        return "Marked not done" if undo else "Done"
    if src == "notion" and t.get("id"):
        cfg = load()
        sources.set_status(
            cfg, t["id"], cfg["notion"].get("new_status") or "Not started" if undo else sources.done_status(cfg)
        )
        _resync_tasks()
        return "Reopened in Notion" if undo else "Done in Notion"
    if t.get("key"):
        (undismiss(t["key"]) if undo else dismiss(t["key"], t.get("title", "")))
        return "Back on your list" if undo else "Marked submitted"
    raise ValueError("nothing to mark")


# the small page a notification button opens after marking a task
_PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>{verb}</title><style>body{{font:15px system-ui,sans-serif;background:#0f1013;color:#e8e8ea;display:grid;place-items:center;height:100vh;margin:0}}
div{{background:#18191d;border:1px solid #2a2b31;border-radius:16px;padding:28px 32px;max-width:420px;text-align:center}}
b{{display:block;font-size:20px;margin:10px 0 6px}}.i{{font-size:30px}}p{{color:#9a9aa3;margin:0 0 18px}}
a{{color:#e8e8ea;background:#26272d;border:1px solid #33343b;border-radius:9px;padding:7px 14px;text-decoration:none;margin:0 4px}}</style>
<div><span class=i>{icon}</span><b>{verb}</b><p>{title}</p>{links}</div>"""


def _link_page(token, undo):
    from . import alerts

    t = alerts.read(token or "")
    if not t:
        return HTMLResponse(
            _PAGE.format(
                icon="⚠",
                verb="Link expired",
                title="Open the dashboard to update it.",
                links='<a href="/">Open dashboard</a>',
            ),
            status_code=400,
        )
    try:
        verb = mark_task(t, undo=undo)
    except Exception as e:
        return HTMLResponse(
            _PAGE.format(
                icon="⚠", verb="Couldn't update it", title=escape(str(e)[:200]), links='<a href="/">Open dashboard</a>'
            ),
            status_code=502,
        )
    other = f'<a href="/a/{"done" if undo else "undo"}?t={token}">{"Mark it again" if undo else "Undo"}</a>'
    return HTMLResponse(
        _PAGE.format(
            icon="↺" if undo else "✓",
            verb=verb,
            title=escape(t.get("title") or ""),
            links=other + '<a href="/">Open dashboard</a>',
        )
    )


_BOTS = ("bot", "crawler", "spider", "preview", "facebookexternalhit", "slack", "discord", "telegram", "whatsapp")


def _is_bot(request: Request | None) -> bool:
    """Chat apps fetch links to preview them; that must not mark anything done."""
    if request is None:  # called directly (tests)
        return False
    ua = (request.headers.get("user-agent") or "").lower()
    return not ua or any(b in ua for b in _BOTS)


@router.get("/a/done", include_in_schema=False)
def link_done(t: str = "", request: Request = None):
    """From a notification button or chat link: signed + expiring, so other sites can't trigger it."""
    if _is_bot(request):
        return HTMLResponse("<p>Open this link in a browser.</p>")
    return _link_page(t, undo=False)


@router.get("/a/undo", include_in_schema=False)
def link_undo(t: str = "", request: Request = None):
    if _is_bot(request):
        return HTMLResponse("<p>Open this link in a browser.</p>")
    return _link_page(t, undo=True)
