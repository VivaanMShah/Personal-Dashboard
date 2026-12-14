"""The chat agent's memory, in data/jarvis.db (file name kept from when the agent was called Jarvis).

    facts  short things Vivaan tells it to remember ("my advisor is Dr. Lee")
    notes  longer free text ("ideas for the robotics project: ...")

Search is SQLite FTS5 keyword search ranked by bm25, no embeddings. (Add an embeddings model
only if keyword search turns out not to be good enough.)
"""
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from ..config import DATA

DB = DATA / "jarvis.db"
STOP = set("""a an and are as at be but by can do does for from had has have he her his how i if in into is it its
me my no not of on or our she so than that the their them then there these they this to up us was we were what
when where which who why will with you your about just also any some get got did tell know remember please jarvis""".split())


def _conn(db: Path | None = None):
    c = sqlite3.connect(db or DB)
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY, text TEXT NOT NULL, created TEXT);
        CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, title TEXT, text TEXT NOT NULL, created TEXT);
        CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(text, content='facts', content_rowid='id');
        CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(title, text, content='notes', content_rowid='id');
        CREATE TRIGGER IF NOT EXISTS facts_ai AFTER INSERT ON facts BEGIN
          INSERT INTO facts_fts(rowid, text) VALUES (new.id, new.text); END;
        CREATE TRIGGER IF NOT EXISTS facts_ad AFTER DELETE ON facts BEGIN
          INSERT INTO facts_fts(facts_fts, rowid, text) VALUES ('delete', old.id, old.text); END;
        CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
          INSERT INTO notes_fts(rowid, title, text) VALUES (new.id, new.title, new.text); END;
        CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
          INSERT INTO notes_fts(notes_fts, rowid, title, text) VALUES ('delete', old.id, old.title, old.text); END;
    """)
    return c


def _query(text: str) -> str | None:
    """Turn free text into an FTS5 OR-query of meaningful words (prefix match)."""
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 3 and w not in STOP]
    words = list(dict.fromkeys(words))[:12]
    return " OR ".join(f'"{w}"*' for w in words) or None


def remember(text: str, kind: str = "fact", title: str = "", db=None) -> str:
    text = text.strip()
    if not text:
        raise ValueError("nothing to remember")
    now = datetime.now().isoformat(timespec="seconds")
    with _conn(db) as c:
        if kind == "note":
            nid = c.execute("INSERT INTO notes (title, text, created) VALUES (?, ?, ?)", (title.strip(), text, now)).lastrowid
            return f"saved note #{nid}"
        dup = c.execute("SELECT id FROM facts WHERE lower(text) = lower(?)", (text,)).fetchone()
        if dup:
            return f"already remembered as fact #{dup['id']}"
        return f"remembered fact #{c.execute('INSERT INTO facts (text, created) VALUES (?, ?)', (text, now)).lastrowid}"


def search(text: str, limit: int = 10, kind: str = "fact", db=None) -> list[dict]:
    q = _query(text)
    if not q:
        return []
    with _conn(db) as c:
        if kind == "note":
            rows = c.execute("""SELECT n.id, n.title, n.text, n.created FROM notes_fts f JOIN notes n ON n.id = f.rowid
                                WHERE notes_fts MATCH ? ORDER BY bm25(notes_fts, 2.0, 1.0) LIMIT ?""", (q, limit))
        else:
            rows = c.execute("""SELECT t.id, t.text, t.created FROM facts_fts f JOIN facts t ON t.id = f.rowid
                                WHERE facts_fts MATCH ? ORDER BY bm25(facts_fts) LIMIT ?""", (q, limit))
        return [dict(r) for r in rows]


def recall(query: str, db=None) -> str:
    facts = search(query, 10, "fact", db)
    notes = search(query, 5, "note", db)
    out = [f"fact #{f['id']}: {f['text']}" for f in facts]
    out += [f"note #{n['id']} {n['title'] or ''}: {n['text'][:600]}" for n in notes]
    return "\n".join(out) or "nothing found"


def forget(kind: str, item_id: int, db=None) -> str:
    table = "notes" if kind == "note" else "facts"
    with _conn(db) as c:
        n = c.execute(f"DELETE FROM {table} WHERE id = ?", (int(item_id),)).rowcount
    return f"forgot {kind} #{item_id}" if n else f"no {kind} #{item_id}"


def list_all(db=None) -> dict:
    with _conn(db) as c:
        return {"facts": [dict(r) for r in c.execute("SELECT * FROM facts ORDER BY id DESC")],
                "notes": [dict(r) for r in c.execute("SELECT * FROM notes ORDER BY id DESC")]}


def prompt_block(user_text: str, limit: int = 10, db=None) -> str:
    """At most `limit` facts relevant to this message, for the system prompt."""
    facts = search(user_text, limit, "fact", db)
    if not facts:
        return ""
    return "Things Vivaan told you to remember (relevant to this message):\n" + "\n".join(f"- {f['text']}" for f in facts)
