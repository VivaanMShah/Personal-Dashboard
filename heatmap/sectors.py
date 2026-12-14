"""Sector + company name per ticker, looked up once from Yahoo and kept in data/sectors.json.

Lookups are slow (~1s each), so they run in one background thread; the heatmap shows
"Unclassified" for a ticker until its sector arrives (usually by the next refresh).
"""
import json
import threading
import time

import yfinance as yf

from agent.config import DATA
from agent.sources.market import NAMES

FILE = DATA / "sectors.json"
RETRY_SECONDS = 24 * 3600  # failed lookups try again a day later
_lock = threading.Lock()
_running = threading.Event()


def is_macro(symbol: str) -> bool:
    """Indices, futures, FX and crypto: ^GSPC, CL=F, DX-Y.NYB, BTC-USD."""
    return symbol.startswith("^") or "=" in symbol or symbol.endswith((".NYB", "-USD"))


def _load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def known() -> dict:
    """{symbol: {"sector": str, "name": str}} for everything looked up so far."""
    with _lock:
        return _load()


def info(symbol: str) -> dict:
    if is_macro(symbol):
        return {"sector": "Macro", "name": NAMES.get(symbol, symbol)}
    return known().get(symbol) or {"sector": None, "name": NAMES.get(symbol, symbol)}


def _lookup(symbol: str) -> dict:
    try:
        i = yf.Ticker(symbol).info or {}
    except Exception:
        return {"sector": None, "name": symbol, "failed": time.time()}
    sector = i.get("sector")
    if not sector:
        qt = (i.get("quoteType") or "").upper()
        sector = {"ETF": "ETFs", "MUTUALFUND": "Funds", "CRYPTOCURRENCY": "Macro", "INDEX": "Macro"}.get(qt)
    name = i.get("shortName") or i.get("longName") or symbol
    return {"sector": sector or "Other", "name": name}


def ensure(symbol: str) -> dict:
    """Same as info(), but looks the ticker up right now if we've never seen it (~1s, used by the stock panel)."""
    if is_macro(symbol) or symbol in known():
        return info(symbol)
    got = _lookup(symbol)
    with _lock:
        cur = _load()
        cur[symbol] = got
        FILE.write_text(json.dumps(cur, indent=1), encoding="utf-8")
    return info(symbol)


def pending() -> bool:
    return _running.is_set()


def fill_missing(symbols) -> None:
    """Look up any tickers we don't know yet, in the background. Safe to call often."""
    have = known()
    now = time.time()
    todo = [s for s in symbols if not is_macro(s)
            and (s not in have or (have[s].get("failed") and now - have[s]["failed"] > RETRY_SECONDS))]
    if not todo or _running.is_set():
        return
    _running.set()

    def run():
        try:
            for s in todo:
                got = _lookup(s)
                with _lock:
                    cur = _load()
                    cur[s] = got
                    FILE.write_text(json.dumps(cur, indent=1), encoding="utf-8")
        finally:
            _running.clear()

    threading.Thread(target=run, daemon=True, name="sector-lookup").start()
