"""Your brokerage positions (data/holdings.json, synced from Robinhood by Claude) priced live with yfinance.

File shape: {"synced_at", "source", "account", "cash", "positions": [{"symbol", "shares", "avg_cost"}]}
Read-only: nothing here trades or talks to the broker.
"""
import json
import threading
import time

from .config import DATA
from .market_lists import clean_symbol

FILE = DATA / "holdings.json"
_cache = {"at": 0, "key": None, "quotes": {}}
_lock = threading.Lock()
TTL = 60


def load() -> dict:
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def validate(positions) -> list:
    out, seen = [], set()
    for p in positions or []:
        if not isinstance(p, dict):
            continue
        try:
            s = clean_symbol(p.get("symbol"))
            shares = float(p.get("shares"))
            cost = float(p["avg_cost"]) if p.get("avg_cost") not in (None, "") else None
        except (TypeError, ValueError):
            continue
        if not s or s in seen or shares <= 0 or (cost is not None and cost < 0):
            continue
        seen.add(s)
        out.append({"symbol": s, "shares": shares, "avg_cost": cost})
    return out


def save_positions(positions, source="Manual") -> dict:
    from datetime import datetime
    d = load()
    d["positions"] = validate(positions)
    d["synced_at"] = datetime.now().isoformat(timespec="seconds")
    d.setdefault("source", source)
    FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")
    return d


def _quotes(symbols, fetch):
    key = tuple(sorted(symbols))
    with _lock:
        if _cache["key"] == key and time.time() - _cache["at"] < TTL:
            return _cache["quotes"]
    q = {x["symbol"]: x for x in fetch(list(key))}
    with _lock:
        _cache.update(at=time.time(), key=key, quotes=q)
    return q


def build(fetch=None) -> dict:
    """Positions with value, today's and total P&L. `fetch` = quote function (market.fetch by default)."""
    d = load()
    pos = validate(d.get("positions"))
    out = {k: d.get(k) for k in ("synced_at", "source", "account")}
    out["cash"] = float(d.get("cash") or 0)
    if not pos:
        return {**out, "positions": [], "totals": None, "error": None}
    if fetch is None:
        from .sources.market import fetch
    err = None
    try:
        q = _quotes([p["symbol"] for p in pos], fetch)
    except Exception as e:
        q, err = {}, f"{type(e).__name__}: {e}"[:200]
    rows, asof = [], None
    for p in pos:
        qt = q.get(p["symbol"])
        row = {**p, "price": None, "value": None, "day_pl": None, "day_pct": None, "total_pl": None, "total_pct": None}
        if qt:
            price, pct = qt["price"], qt["change_pct"]
            value = price * p["shares"]
            prev = value / (1 + pct / 100)
            row.update(price=price, value=round(value, 2), day_pl=round(value - prev, 2), day_pct=pct, name=qt.get("name"))
            asof = max(asof or "", qt.get("asof") or "")
            if p["avg_cost"]:
                cost = p["avg_cost"] * p["shares"]
                row.update(total_pl=round(value - cost, 2), total_pct=round((value / cost - 1) * 100, 2))
        rows.append(row)
    priced = [r for r in rows if r["value"] is not None]
    value = sum(r["value"] for r in priced)
    day = sum(r["day_pl"] for r in priced)
    costed = [r for r in priced if r["avg_cost"]]
    cost = sum(r["avg_cost"] * r["shares"] for r in costed)
    for r in rows:
        r["weight"] = round(r["value"] / value * 100, 1) if value and r["value"] else None
    rows.sort(key=lambda r: -(r["value"] or 0))
    totals = {
        "value": round(value + out["cash"], 2), "invested": round(value, 2),
        "day_pl": round(day, 2), "day_pct": round(day / (value - day) * 100, 2) if value - day else None,
        "total_pl": round(sum(r["value"] for r in costed) - cost, 2) if costed else None,
        "total_pct": round((sum(r["value"] for r in costed) / cost - 1) * 100, 2) if cost else None,
    }
    return {**out, "positions": rows, "totals": totals, "asof": asof, "error": err}
