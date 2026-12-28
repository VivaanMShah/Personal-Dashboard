"""Your ticker lists and your Robinhood holdings.

Lists ("Indices & macro", "Watchlist", anything you add) live in data/market_lists.json and feed the Markets card
and the heatmap. The first list is the market overview; the rest count as watchlists for move alerts.

Holdings are read from data/holdings.json (synced by robinhood.py, a CSV upload, or typed in) and priced live with
yfinance. Nothing here trades.
"""

import json
import os
import re
import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import refresh, sources
from .config import DATA, load, own_page

# --- Ticker lists ---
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


# --- Holdings ---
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


def write_holdings(d: dict) -> None:
    """Swap in a new holdings.json in one step, so nothing ever reads half a file."""
    tmp = HOLDINGS_FILE.with_name("holdings.tmp.json")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    os.replace(tmp, HOLDINGS_FILE)


def save_positions(positions, source="Manual") -> dict:
    from datetime import datetime

    d = load_holdings()
    d["positions"] = validate_holdings(positions)
    d["synced_at"] = datetime.now().isoformat(timespec="seconds")
    d.setdefault("source", source)
    HOLDINGS_FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")
    return d


def _number(v) -> float | None:
    """'$1,234.50', '(12.5)', '3S' -> a float, or None."""
    s = str(v or "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[^0-9.\-]", "", s)
    try:
        n = float(s)
    except ValueError:
        return None
    return -n if neg else n


def _col(header: list[str], *names) -> int | None:
    """Index of the first column whose name contains one of `names` (case and spacing ignored)."""
    norm = [re.sub(r"[^a-z]", "", h.lower()) for h in header]
    for want in names:
        for i, h in enumerate(norm):
            if want in h:
                return i
    return None


def parse_csv(text: str) -> tuple[list[dict], str]:
    """(positions, what it was) from a broker CSV. Two kinds are understood:

    a positions list   a Symbol column, a Quantity/Shares column and, optionally, an average cost column
                       (exports from Fidelity, Schwab, Vanguard, E*Trade, a spreadsheet you made...)
    Robinhood activity Robinhood > Account > Reports and statements > Reports: the CSV of every trade. Buys and sells are
                       replayed oldest first to get today's shares and average cost; stock splits add shares.
    Raises ValueError with a plain message when it's neither."""
    import csv
    import io

    rows = [r for r in csv.reader(io.StringIO(text.lstrip("\ufeff"))) if any(c.strip() for c in r)]
    if not rows:
        raise ValueError("That file is empty")
    head = rows[0]
    code, inst = _col(head, "transcode"), _col(head, "instrument")
    if code is not None and inst is not None:
        qty, price, when = _col(head, "quantity"), _col(head, "price"), _col(head, "activitydate")
        if qty is None or price is None:
            raise ValueError("This looks like a Robinhood report but has no Quantity or Price column")

        def day(r):
            from datetime import datetime

            try:
                return datetime.strptime(r[when].strip(), "%m/%d/%Y")
            except (TypeError, ValueError, IndexError):
                return datetime.min

        trades = [r for r in rows[1:] if len(r) > max(code, inst, qty, price) and r[inst].strip()]
        book: dict[str, list[float]] = {}  # symbol -> [shares, total cost]
        for r in sorted(trades, key=day):  # Robinhood lists newest first
            sym, kind, q, p = r[inst].strip().upper(), r[code].strip().upper(), _number(r[qty]), _number(r[price])
            if not q:
                continue
            s = book.setdefault(sym, [0.0, 0.0])
            if kind == "BUY" and p is not None:
                s[0] += q
                s[1] += q * p
            elif kind == "SELL" and s[0] > 0:
                avg = s[1] / s[0]
                s[0] = max(0.0, s[0] - q)
                s[1] = avg * s[0]
            elif kind in ("SPL", "SPR"):  # split: extra shares at no cost
                s[0] += q
        pos = [
            {"symbol": k, "shares": round(v[0], 6), "avg_cost": round(v[1] / v[0], 4)}
            for k, v in book.items()
            if v[0] > 1e-6
        ]
        return validate_holdings(pos), "Robinhood activity report"
    sym = _col(head, "symbol", "ticker")
    qty = _col(head, "quantity", "shares", "qty")
    if sym is None or qty is None:
        raise ValueError(
            "Couldn't find a Symbol and a Quantity column. Export positions, or Robinhood's activity report"
        )
    avg = _col(head, "averagecost", "avgcost", "averageprice", "avgprice", "costpershare", "costshare", "averagebuy")
    total = None if avg is not None else _col(head, "costbasistotal", "totalcost", "costbasis")
    pos = []
    for r in rows[1:]:
        if len(r) <= max(sym, qty):
            continue
        q = _number(r[qty])
        if not q or not r[sym].strip():
            continue
        cost = _number(r[avg]) if avg is not None and avg < len(r) else None
        if cost is None and total is not None and total < len(r) and _number(r[total]) is not None:
            cost = _number(r[total]) / q
        pos.append({"symbol": r[sym].strip().upper(), "shares": q, "avg_cost": cost})
    return validate_holdings(pos), "positions list"


def import_csv(text: str, save: bool) -> dict:
    """Parse a broker CSV; with save=True it replaces your positions (cash and account are kept)."""
    from datetime import datetime

    pos, kind = parse_csv(text)
    if not pos:
        raise ValueError("No open positions found in that file")
    if save:
        d = load_holdings()
        d.update(
            positions=pos,
            source="Robinhood (CSV)" if kind.startswith("Robinhood") else "CSV import",
            synced_at=datetime.now().isoformat(timespec="seconds"),
        )
        HOLDINGS_FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")
    return {"kind": kind, "positions": pos, "saved": save}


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


# --- Routes ---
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


class ImportIn(BaseModel):
    csv: str
    save: bool = False


@router.post("/api/holdings/import", dependencies=[Depends(own_page)])
def holdings_import(body: ImportIn):
    """Settings > Portfolio: preview a broker CSV (save=false), then replace your positions with it (save=true)."""
    if len(body.csv) > 5_000_000:
        raise HTTPException(400, "That file is too big")
    try:
        return import_csv(body.csv, body.save)
    except ValueError as e:
        raise HTTPException(400, str(e))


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
