"""Market heatmap (moved here from Microvest MarketInfo).

  data.py        tiles for your market lists + per-stock history with indicators
  indicators.py  technical indicator math (SMA/EMA/BB/RSI/MACD/...)
  sectors.py     sector + company name lookups, cached in data/sectors.json
  api.py         /api/heatmap routes (mounted in agent/server.py)

The page side lives in web-next/components/heatmap/.
"""

import json
import math
import threading
import time

import numpy as np
import pandas as pd
import yfinance as yf
from fastapi import APIRouter, HTTPException

from agent import markets
from agent.config import DATA
from agent.sources import NAMES, YF_LOCK

from .indicators import DEFAULT_INDICATORS, INDICATOR_GROUPS, INDICATOR_SPECS, compute_indicators

# ---- Market heatmap (moved here from Microvest MarketInfo).


# ---- Sector + company name per ticker, looked up once from Yahoo and kept in data/sectors.json.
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
    todo = [
        s
        for s in symbols
        if not is_macro(s) and (s not in have or (have[s].get("failed") and now - have[s]["failed"] > RETRY_SECONDS))
    ]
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


# ---- Heatmap data: one tile per ticker in your market lists, plus per-stock history with indicators.
TILE_TTL = 60  # seconds; the page polls about once a minute
HIST_TTL = 600
_cache_lock = threading.Lock()
_tiles = {"at": 0.0, "key": None, "data": None}
_hist = {}  # symbol -> (at, DataFrame)

# Which columns each indicator draws, and how. Panes: overlay (on price), volume, or its own lower pane.
SERIES = {
    "sma20": [("SMA20", "line")],
    "sma50": [("SMA50", "line")],
    "sma100": [("SMA100", "line")],
    "sma200": [("SMA200", "line")],
    "ema9": [("EMA9", "line")],
    "ema21": [("EMA21", "line")],
    "ema50": [("EMA50", "line")],
    "vwap": [("VWAP", "dash")],
    "bbands": [("BB_UP", "line"), ("BB_MID", "dash"), ("BB_LOW", "line")],
    "ichimoku": [("TENKAN", "line"), ("KIJUN", "line"), ("SENKOU_A", "dash"), ("SENKOU_B", "dash")],
    "donchian": [("DONCHIAN_HIGH", "dash"), ("DONCHIAN_LOW", "dash")],
    "psar": [("PSAR", "dots")],
    "supertrend": [("SUPERTREND", "line")],
    "rsi14": [("RSI14", "line")],
    "rsi29": [("RSI29", "line")],
    "macd": [("MACD_HIST", "hist"), ("MACD", "line"), ("MACD_SIGNAL", "line2")],
    "stochastic": [("STOCH_K", "line"), ("STOCH_D", "line2")],
    "adx": [("ADX", "line")],
    "cci": [("CCI", "line")],
    "atr": [("ATR", "line")],
    "roc": [("ROC", "line")],
    "mfi": [("MFI", "line")],
    "obv": [("OBV", "line")],
    "volume_ma": [("VOLUME_MA", "line")],
}
LEVELS = {"rsi14": [30, 70], "rsi29": [30, 70], "stochastic": [20, 80], "mfi": [20, 80], "cci": [-100, 100]}


def _num(v, nd=4):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else round(v, nd)


def _pct(a, b):
    return _num((a / b - 1) * 100, 2) if b else None


def _frame(df, symbol):
    if isinstance(df.columns, pd.MultiIndex):
        if symbol not in df.columns.get_level_values(0):
            return pd.DataFrame()
        return df[symbol]
    return df


# ---------------------------------------------------------------- tiles
def tiles(force: bool = False) -> dict:
    lists = markets.get()
    symbols = markets.all_symbols(lists)
    key = tuple(symbols)
    with _cache_lock:
        if not force and _tiles["key"] == key and time.time() - _tiles["at"] < TILE_TTL:
            return _with_sectors(_tiles["data"])

    fill_missing(symbols)
    out, errors = [], []
    if symbols:
        with YF_LOCK:
            df = yf.download(
                symbols, period="1mo", interval="1d", auto_adjust=False, progress=False, group_by="ticker", threads=True
            )
        member = {s: [l["name"] for l in lists if s in l["symbols"]] for s in symbols}
        for s in symbols:
            try:
                f = _frame(df, s).dropna(subset=["Close"])
                if len(f) < 2:
                    errors.append(s)
                    continue
                last, prev = f.iloc[-1], f.iloc[-2]
                price, prev_close = float(last["Close"]), float(prev["Close"])
                closes = f["Close"].astype(float)
                vol = float(last.get("Volume") or 0)
                dollar = price * vol
                meta = info(s)
                out.append(
                    {
                        "symbol": s,
                        "name": meta["name"],
                        "sector": meta["sector"] or "Unclassified",
                        "lists": member[s],
                        "price": _num(price, 2),
                        "prev_close": _num(prev_close, 2),
                        "change": _num(price - prev_close, 2),
                        "change_pct": _pct(price, prev_close),
                        "chg_5d": _pct(price, float(closes.iloc[-6])) if len(closes) > 5 else None,
                        "chg_1m": _pct(price, float(closes.iloc[0])),
                        "open": _num(last.get("Open"), 2),
                        "high": _num(last.get("High"), 2),
                        "low": _num(last.get("Low"), 2),
                        "volume": int(vol) if vol else 0,
                        # tile area: log of dollar volume (as in MarketInfo); None = no volume (indices), page uses the median
                        "weight": _num(np.log10(dollar), 3) if dollar > 1 else None,
                        "spark": [_num(c, 2) for c in closes.tolist()],
                        "asof": str(f.index[-1].date()),
                    }
                )
            except Exception:
                errors.append(s)

    data = {
        "updated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "asof": max((t["asof"] for t in out), default=None),
        "lists": [{"name": l["name"], "symbols": l["symbols"]} for l in lists],
        "tiles": out,
        "missing": errors,
    }
    with _cache_lock:
        _tiles.update(at=time.time(), key=key, data=data)
    return _with_sectors(data)


def _with_sectors(data: dict) -> dict:
    """Sector lookups finish in the background, so apply the latest ones on every request (cheap)."""
    tiles_ = []
    for t in data["tiles"]:
        meta = info(t["symbol"])
        tiles_.append({**t, "name": meta["name"], "sector": meta["sector"] or "Unclassified"})
    return {**data, "tiles": tiles_, "sectors_pending": pending()}


# ---------------------------------------------------------------- history + indicators
def _history_frame(symbol: str) -> pd.DataFrame:
    with _cache_lock:
        hit = _hist.get(symbol)
        if hit and time.time() - hit[0] < HIST_TTL:
            return hit[1]
    with YF_LOCK:
        df = yf.download(symbol, period="2y", interval="1d", auto_adjust=True, progress=False, multi_level_index=False)
    if isinstance(df.columns, pd.MultiIndex):
        df = df.xs(symbol, axis=1, level=-1) if symbol in df.columns.get_level_values(-1) else df.droplevel(-1, axis=1)
    df = df.dropna(subset=["Close"])
    with _cache_lock:
        _hist[symbol] = (time.time(), df)
        if len(_hist) > 40:  # keep memory small
            oldest = min(_hist, key=lambda k: _hist[k][0])
            _hist.pop(oldest, None)
    return df


def catalog() -> dict:
    return {
        "specs": {
            k: {"label": v["label"], "pane": v["pane"], "color": v["color"], "levels": LEVELS.get(k)}
            for k, v in INDICATOR_SPECS.items()
        },
        "groups": INDICATOR_GROUPS,
        "defaults": DEFAULT_INDICATORS,
    }


def history(symbol: str, selected) -> dict:
    df = _history_frame(symbol)
    if len(df) < 2:
        raise LookupError(f"No price history for {symbol}")
    selected = [k for k in (selected or DEFAULT_INDICATORS) if k in INDICATOR_SPECS]
    ind = compute_indicators(df, selected + ["rsi14", "sma50", "sma200"])
    times = [d.strftime("%Y-%m-%d") for d in ind.index]

    def col(name):
        return [{"time": t, "value": v} for t, v in zip(times, (_num(x) for x in ind[name].tolist())) if v is not None]

    series = {}
    for key in selected:
        spec = INDICATOR_SPECS[key]
        series[key] = {
            "label": spec["label"],
            "pane": spec["pane"],
            "color": spec["color"],
            "levels": LEVELS.get(key),
            "lines": [{"name": c, "style": style, "data": col(c)} for c, style in SERIES[key] if c in ind],
        }

    candles = [
        {
            "time": t,
            "open": _num(o, 2),
            "high": _num(h, 2),
            "low": _num(l, 2),
            "close": _num(c, 2),
            "volume": int(v or 0),
        }
        for t, o, h, l, c, v in zip(times, df["Open"], df["High"], df["Low"], df["Close"], df["Volume"])
    ]
    close = df["Close"].astype(float)
    last, prev = float(close.iloc[-1]), float(close.iloc[-2])
    year = close.iloc[-252:]
    this_year = close[close.index.year == close.index[-1].year]
    meta = ensure(symbol)  # tickers looked up from the search box aren't in the cache yet
    stats = {
        "price": _num(last, 2),
        "prev_close": _num(prev, 2),
        "change": _num(last - prev, 2),
        "change_pct": _pct(last, prev),
        "open": _num(df["Open"].iloc[-1], 2),
        "high": _num(df["High"].iloc[-1], 2),
        "low": _num(df["Low"].iloc[-1], 2),
        "volume": int(df["Volume"].iloc[-1] or 0),
        "avg_volume": int(df["Volume"].iloc[-30:].mean() or 0),
        "high_52w": _num(year.max(), 2),
        "low_52w": _num(year.min(), 2),
        "chg_1y": _pct(last, float(year.iloc[0])),
        "chg_ytd": _pct(last, float(this_year.iloc[0])) if len(this_year) else None,
        "rsi14": _num(ind["RSI14"].iloc[-1], 1),
        "vs_sma50": _pct(last, float(ind["SMA50"].iloc[-1])) if not np.isnan(ind["SMA50"].iloc[-1]) else None,
        "vs_sma200": _pct(last, float(ind["SMA200"].iloc[-1])) if not np.isnan(ind["SMA200"].iloc[-1]) else None,
        "asof": times[-1],
    }
    return {
        "symbol": symbol,
        "name": meta["name"],
        "sector": meta["sector"],
        "candles": candles,
        "indicators": series,
        "stats": stats,
    }


# ---- /api/heatmap routes, mounted by agent/server.py.
router = APIRouter(prefix="/api/heatmap")


@router.get("")
def heatmap(force: bool = False):
    """Tiles for every ticker in your market lists (cached ~60s)."""
    try:
        return tiles(force=force)
    except Exception as e:
        raise HTTPException(502, f"Couldn't load quotes: {e}"[:200])


@router.get("/indicators")
def indicators():
    return catalog()


@router.get("/history/{symbol}")
def api_history(symbol: str, ind: str = ""):
    try:
        sym = markets.clean_symbol(symbol)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        return history(sym, [k for k in ind.split(",") if k] or None)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(502, f"Couldn't load {sym}: {e}"[:200])
