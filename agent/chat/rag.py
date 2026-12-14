"""Retrieval over everything on the dashboard, so the chat can answer from your own data.

Every refresh's snapshot (tasks, calendar, email, news, quotes, brief), plus holdings, ideas, alerts, market lists
and saved memory, is cut into small documents. A question is matched against them with BM25 (plain keyword
ranking: no embedding model needed, instant on a few hundred documents). The best few go into the prompt;
the `search_dashboard` tool lets the model dig for more.
"""
import json
import math
import re
from collections import Counter

from ..config import DATA

WORD = re.compile(r"[a-z0-9][a-z0-9.^$%-]*", re.I)
STOP = set("a an the and or of to in on for is are was be by at it this that with from as what when who how do does "
           "did my me i you your any about can should will would there their have has had not no yes".split())


def _toks(text: str):
    return [w for w in (m.group(0).lower().strip(".-") for m in WORD.finditer(text or "")) if w and w not in STOP]


def _load(name):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except Exception:
        return None


def documents(snap: dict) -> list[dict]:
    """[{kind, title, text}] for everything the dashboard knows."""
    out = []

    def add(kind, title, text=""):
        if title or text:
            out.append({"kind": kind, "title": str(title or "")[:200], "text": str(text or "")[:800]})

    for t in snap.get("tasks", []):
        add("task", t.get("title"), f"due {t.get('due') or 'no date'} · {t.get('course') or ''} · from {t.get('source')}"
            + (f" · {t.get('type')}" if t.get("type") else "") + (f" · {t.get('status')}" if t.get("status") else ""))
    for e in snap.get("calendar", []):
        add("calendar", e.get("title"), f"at {e.get('due')}")
    for m in snap.get("email", []):
        add("email", f"{m.get('from')}: {m.get('title')}",
            f"{'unread' if m.get('unread', True) else 'read'} · {m.get('date')} · {m.get('summary') or m.get('snippet') or ''}")
    for m in snap.get("email_hidden", [])[:40]:
        add("email (filtered)", f"{m.get('from')}: {m.get('title')}", f"{m.get('date')} · filtered: {m.get('hidden')}")
    for k in ("news_market", "news_world"):
        for n in snap.get(k, []):
            add("news", n.get("title"), f"{n.get('source')} · {n.get('published')} · {n.get('summary') or ''}")
    for q in snap.get("market", []) + snap.get("watchlist", []):
        add("quote", f"{q.get('symbol')} {q.get('name') or ''}",
            f"price {q.get('price')} · {q.get('change_pct', 0):+.2f}% today · as of {q.get('asof')}")
    b = snap.get("brief") or {}
    for para in re.split(r"\n\s*\n", b.get("text") or ""):
        add("brief", f"brief ({b.get('at')})", para)

    h = _load("holdings.json") or {}
    for p in h.get("positions", []):
        add("holding", p.get("symbol"), f"{p.get('shares')} shares, avg cost {p.get('avg_cost')} · synced {h.get('synced_at')}")
    if h.get("cash") is not None:
        add("holding", "cash", f"{h.get('cash')} in {h.get('account')}")
    for l in (_load("market_lists.json") or {}).get("lists", []):
        add("market list", l.get("name"), ", ".join(l.get("symbols", [])))
    sug = _load("suggestions.json") or {}
    for i in sug.get("items", []) if isinstance(sug, dict) else []:
        add("idea", i.get("title") or i.get("kind"), i.get("text") or i.get("body") or "")
    al = _load("alerts.json") or {}
    for a in (al.get("history") or [])[-25:]:
        add("alert", a.get("title"), f"{a.get('at')} · {a.get('message')}")
    try:
        from . import memory
        mem = memory.list_all()
        for f in mem.get("facts", []) if isinstance(mem, dict) else []:
            add("memory", "fact", f.get("text") or f.get("fact"))
        for n in mem.get("notes", []) if isinstance(mem, dict) else []:
            add("memory", n.get("title") or "note", n.get("text") or n.get("body"))
    except Exception:
        pass
    return out


def search(query: str, snap: dict, k: int = 8, kinds=None) -> list[dict]:
    """Top-k documents for the query by BM25. kinds limits to e.g. {"email", "task"}."""
    docs = [d for d in documents(snap) if not kinds or d["kind"] in kinds]
    q = _toks(query)
    if not docs or not q:
        return []
    toks = [_toks(d["kind"] + " " + d["title"] + " " + d["text"]) for d in docs]
    n, avg = len(docs), sum(map(len, toks)) / max(1, len(docs))
    df = Counter(w for t in toks for w in set(t))
    k1, b = 1.4, 0.75
    scored = []
    for d, t in zip(docs, toks):
        tf, s = Counter(t), 0.0
        for w in q:
            if tf[w]:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * len(t) / avg))
        if s > 0:
            scored.append((s, d))
    scored.sort(key=lambda x: -x[0])
    return [d for _, d in scored[:k]]


def fmt(docs) -> str:
    return "\n".join(f"- [{d['kind']}] {d['title']}" + (f" — {d['text']}" if d["text"] else "") for d in docs)


def prompt_block(query: str, snap: dict, k: int = 8) -> str:
    hits = search(query, snap, k)
    if not hits:
        return ""
    return ("FROM THE DASHBOARD (retrieved for this question; it's Vivaan's own data, use it, cite dates):\n" + fmt(hits))
