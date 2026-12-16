"""Named ticker lists ("Indices & macro", "Watchlist", anything you add).

Used by the Markets card and the Heatmap tab. Stored in data/market_lists.json, served at /api/market/lists.
The first list is the market overview; the rest count as watchlists (±move alerts).
"""

import json
import re
import threading
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import refresh, sources
from .config import DATA, load

# ---- Named ticker lists ("Indices & macro", "Watchlist", anything you add).
LISTS_FILE = DATA / "market_lists.json"
SYMBOL = re.compile(r"^[A-Z0-9^.=\-]{1,15}$")
MAX_LISTS, MAX_SYMBOLS, MAX_NAME = 12, 50, 40
_lock = threading.Lock()


def _seed():
    """First run: start from the indices/watchlist in config.toml [market]."""
    m = load().get("market", {})
    return [
        {"name": "Indices & macro", "symbols": list(m.get("indices", []))},
        {"name": "Watchlist", "symbols": list(m.get("watchlist", []))},
    ]


def clean_symbol(s) -> str:
    s = str(s or "").strip().upper()
    if not SYMBOL.match(s):
        raise ValueError(f"'{s}' isn't a valid ticker")
    return s


def validate_list(lists) -> list:
    if not isinstance(lists, list) or not lists:
        raise ValueError("need at least one list")
    if len(lists) > MAX_LISTS:
        raise ValueError(f"at most {MAX_LISTS} lists")
    out, names = [], set()
    for lst in lists:
        name = str((lst or {}).get("name", "")).strip()[:MAX_NAME]
        if not name:
            raise ValueError("every list needs a name")
        if name.lower() in names:
            raise ValueError(f"two lists are called '{name}'")
        names.add(name.lower())
        syms = []
        for s in lst.get("symbols") or []:
            s = clean_symbol(s)
            if s not in syms:
                syms.append(s)
        if len(syms) > MAX_SYMBOLS:
            raise ValueError(f"'{name}' has more than {MAX_SYMBOLS} tickers")
        out.append({"name": name, "symbols": syms})
    return out


def get() -> list:
    with _lock:
        try:
            return validate_list(json.loads(LISTS_FILE.read_text(encoding="utf-8"))["lists"])
        except FileNotFoundError:
            lists = _seed()
            LISTS_FILE.write_text(json.dumps({"lists": lists}, indent=1), encoding="utf-8")
            return lists
        except Exception:
            return _seed()


def save(lists) -> list:
    lists = validate_list(lists)
    with _lock:
        LISTS_FILE.write_text(json.dumps({"lists": lists}, indent=1), encoding="utf-8")
    return lists


def all_symbols(lists) -> list:
    seen = []
    for lst in lists:
        for s in lst["symbols"]:
            if s not in seen:
                seen.append(s)
    return seen


def build_lists(lists, quotes) -> dict:
    """Snapshot keys: market_lists (for the page), plus market/watchlist for brief, alerts and Jarvis."""
    by = {q["symbol"]: q for q in quotes}
    out = [
        {
            "name": l["name"],
            "quotes": [by[s] for s in l["symbols"] if s in by],
            "missing": [s for s in l["symbols"] if s not in by],
        }
        for l in lists
    ]
    watch, seen = [], set(lists[0]["symbols"]) if lists else set()
    for l in lists[1:]:
        for s in l["symbols"]:
            if s in by and s not in seen:
                seen.add(s)
                watch.append(by[s])
    return {"market_lists": out, "market": out[0]["quotes"] if out else [], "watchlist": watch}


# ---- Your brokerage positions (data/holdings.json, synced from Robinhood by Claude) priced live with yfinance.
HOLDINGS_FILE = DATA / "holdings.json"
_cache = {"at": 0, "key": None, "quotes": {}}
_holdings_lock = threading.Lock()
TTL = 60


def load_holdings() -> dict:
    try:
        d = json.loads(HOLDINGS_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def validate_holdings(positions) -> list:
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

    d = load_holdings()
    d["positions"] = validate_holdings(positions)
    d["synced_at"] = datetime.now().isoformat(timespec="seconds")
    d.setdefault("source", source)
    HOLDINGS_FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")
    return d


def _quotes(symbols, fetch):
    key = tuple(sorted(symbols))
    with _holdings_lock:
        if _cache["key"] == key and time.time() - _cache["at"] < TTL:
            return _cache["quotes"]
    q = {x["symbol"]: x for x in fetch(list(key))}
    with _holdings_lock:
        _cache.update(at=time.time(), key=key, quotes=q)
    return q


def build_holdings(fetch=None) -> dict:
    """Positions with value, today's and total P&L. `fetch` = quote function (market.fetch by default)."""
    d = load_holdings()
    pos = validate_holdings(d.get("positions"))
    out = {k: d.get(k) for k in ("synced_at", "source", "account")}
    out["cash"] = float(d.get("cash") or 0)
    if not pos:
        return {**out, "positions": [], "totals": None, "error": None}
    if fetch is None:
        from .sources import fetch_market as fetch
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
            row.update(
                price=price, value=round(value, 2), day_pl=round(value - prev, 2), day_pct=pct, name=qt.get("name")
            )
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
        "value": round(value + out["cash"], 2),
        "invested": round(value, 2),
        "day_pl": round(day, 2),
        "day_pct": round(day / (value - day) * 100, 2) if value - day else None,
        "total_pl": round(sum(r["value"] for r in costed) - cost, 2) if costed else None,
        "total_pct": round((sum(r["value"] for r in costed) / cost - 1) * 100, 2) if cost else None,
    }
    return {**out, "positions": rows, "totals": totals, "asof": asof, "error": err}


# ---- Markets tab: your ticker lists (Markets card + Heatmap), a quote check before adding one, and Robinhood holdings.
router = APIRouter()


@router.get("/api/holdings")
def holdings_get():
    """Portfolio card: data/holdings.json priced live."""
    return build_holdings()


class HoldingsIn(BaseModel):
    positions: list[dict]


@router.put("/api/holdings")
def holdings_put(body: HoldingsIn):
    save_positions(body.positions)
    return build_holdings()


@router.get("/api/market/lists")
def market_lists_get():
    """Your ticker lists (Markets card + Heatmap tab)."""
    return {"lists": get()}


class ListsIn(BaseModel):
    lists: list


@router.put("/api/market/lists")
def market_lists_put(body: ListsIn):
    try:
        lists = save(body.lists)
    except ValueError as e:
        raise HTTPException(400, str(e))
    threading.Thread(target=refresh.refresh_market, daemon=True).start()
    return {"lists": lists}


@router.get("/api/market/quote")
def market_quote(symbol: str):
    """Check a ticker exists before adding it (and show its price right away)."""
    try:
        sym = clean_symbol(symbol)
        return sources.fetch_market([sym])[0]
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(
            404, f"No quote for {symbol.upper()}. Check the ticker (Yahoo format, e.g. BRK-B, ^GSPC, BTC-USD)."
        )
