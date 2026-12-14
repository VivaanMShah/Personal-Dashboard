"""Your own tasks, stored in SQLite."""
import sqlite3
from datetime import datetime

from .config import DATA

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
    """Stable id for a Carmen/Notion/calendar item (they have no id we can rely on)."""
    return f"{t.get('source', '')}|{t.get('title', '')}|{(t.get('due') or '')[:16]}"


def dismiss(key, title=""):
    """Mark an external item as handed in: it stops showing until you undo."""
    with _dconn() as c:
        c.execute("INSERT OR REPLACE INTO dismissed (key, title, at) VALUES (?, ?, ?)",
                  (key, title, datetime.now().isoformat(timespec="seconds")))


def undismiss(key):
    with _dconn() as c:
        c.execute("DELETE FROM dismissed WHERE key = ?", (key,))


def dismissed_keys() -> set:
    with _dconn() as c:
        return {r["key"] for r in c.execute("SELECT key FROM dismissed")}


def dismissed_today() -> int:
    with _dconn() as c:
        return c.execute("SELECT COUNT(*) FROM dismissed WHERE at >= ?", (datetime.now().date().isoformat(),)).fetchone()[0]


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


def done_today():
    """Tasks you finished today (for the progress ring)."""
    today = datetime.now().date().isoformat()
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM tasks WHERE done = 1 AND completed >= ?", (today,)).fetchone()[0]
