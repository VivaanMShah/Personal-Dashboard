"""Alerts you set yourself, usually by asking Hermes in chat ("tell me if NVDA drops 5%", "remind me Friday at 6").

Kinds (data/user_alerts.json):
  price     symbol crosses a level: op "above" / "below", value
  move      symbol's day move reaches pct (either way, or op "up" / "down")
  reminder  a message at a time
Each fires once, then shows as fired on the Alerts card. Checked every minute by invest/loop.py.
"""
from datetime import datetime

from ..invest import store
from . import routines

FILE = "user_alerts.json"


def _load() -> dict:
    d = store.read(FILE, {})
    d.setdefault("items", [])
    return d


def all_alerts() -> list[dict]:
    return _load()["items"]


def _add(item: dict) -> dict:
    with store.lock():
        d = _load()
        item = {"id": max((i["id"] for i in d["items"]), default=0) + 1, "created": datetime.now().isoformat(timespec="seconds"),
                "fired": None, **item}
        d["items"].append(item)
        d["items"] = [i for i in d["items"] if not i.get("fired")][-80:] + [i for i in d["items"] if i.get("fired")][-20:]
        store.write(FILE, d)
        return item


def _symbol(s) -> str:
    from ..market_lists import clean_symbol
    return clean_symbol(s)


def add_price(symbol, op: str, value: float, note: str = "") -> dict:
    if op not in ("above", "below"):
        raise ValueError("op must be above or below")
    value = float(value)
    if value <= 0:
        raise ValueError("price must be positive")
    return _add({"kind": "price", "symbol": _symbol(symbol), "op": op, "value": value, "note": str(note)[:200]})


def add_move(symbol, pct: float, op: str = "either", note: str = "") -> dict:
    if op not in ("either", "up", "down"):
        raise ValueError("op must be either, up or down")
    pct = abs(float(pct))
    if not 0 < pct <= 50:
        raise ValueError("pct must be between 0 and 50")
    return _add({"kind": "move", "symbol": _symbol(symbol), "op": op, "pct": pct, "note": str(note)[:200]})


def add_reminder(title: str, at: str, note: str = "") -> dict:
    when = routines.parse_dt(at)
    if not when:
        raise ValueError("at must be a date-time like 2026-12-11T18:00")
    if not str(title or "").strip():
        raise ValueError("empty reminder")
    return _add({"kind": "reminder", "title": str(title).strip()[:160], "at": when.isoformat(timespec="minutes"),
                 "note": str(note)[:200]})


def delete(alert_id: int) -> bool:
    with store.lock():
        d = _load()
        n = len(d["items"])
        d["items"] = [i for i in d["items"] if i["id"] != int(alert_id)]
        store.write(FILE, d)
        return len(d["items"]) < n


def describe(i: dict) -> str:
    if i["kind"] == "price":
        return f"{i['symbol']} {i['op']} ${i['value']:g}"
    if i["kind"] == "move":
        way = {"either": "moves", "up": "rises", "down": "falls"}[i.get("op", "either")]
        return f"{i['symbol']} {way} {i['pct']:g}% in a day"
    return f"{i['title']} at {i['at']}"


def hits(items: list[dict], quotes: dict, now: datetime) -> list[tuple[dict, str]]:
    """(alert, message) for every unfired alert that should fire now."""
    out = []
    for i in items:
        if i.get("fired"):
            continue
        if i["kind"] == "reminder":
            when = routines.parse_dt(i["at"])
            if when and when <= now:
                out.append((i, i.get("note") or f"Reminder you set for {i['at']}"))
            continue
        q = quotes.get(i["symbol"])
        if not q:
            continue
        p, c = q["price"], q.get("change_pct") or 0
        if i["kind"] == "price" and ((i["op"] == "above" and p >= i["value"]) or (i["op"] == "below" and p <= i["value"])):
            out.append((i, f"{i['symbol']} at ${p} ({c:+.2f}% today), as of {q.get('asof')}"))
        elif i["kind"] == "move" and abs(c) >= i["pct"] and (i.get("op", "either") == "either" or (c > 0) == (i["op"] == "up")):
            out.append((i, f"{i['symbol']} {c:+.2f}% today, at ${p}, as of {q.get('asof')}"))
    return out


def check(now: datetime | None = None, quotes_fn=None, cfg=None) -> list[dict]:
    """Fire what's due. Reminders always go out; price alerts need quotes (fetched only when some exist)."""
    now = now or datetime.now()
    items = [i for i in all_alerts() if not i.get("fired")]
    if not items:
        return []
    syms = sorted({i["symbol"] for i in items if i["kind"] != "reminder"})
    if syms:
        from ..invest import quotes as q
        quotes = (quotes_fn or q.get)(syms)
    else:
        quotes = {}
    fired = []
    for i, msg in hits(items, quotes, now):
        title = i["title"] if i["kind"] == "reminder" else f"Your alert: {describe(i)}"
        routines.push({"kind": "custom", "key": f"usr|{i['id']}", "title": title,
                       "message": msg + (f"\n{i['note']}" if i.get("note") and i["kind"] != "reminder" else "")},
                      cfg, now, quiet_ok=i["kind"] == "reminder")
        fired.append(i["id"])
    if fired:
        with store.lock():
            d = _load()
            for i in d["items"]:
                if i["id"] in fired:
                    i["fired"] = now.isoformat(timespec="seconds")
            store.write(FILE, d)
    return [i for i in items if i["id"] in fired]

