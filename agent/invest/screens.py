"""Daily screens over your holdings and watchlist: what's unusual today.

From a year of daily bars (Yahoo Finance): volume vs its 20-day average, new or near 52-week highs/lows,
gaps at the open, and RSI(14) extremes. Saved to data/screens.json every 15 minutes in market hours.
Holdings that make a new 52-week high/low, gap 5%+ or trade 3x normal volume send a "stocks" alert.
"""
from datetime import datetime

import pandas as pd

from . import store, tickers

FILE = "screens.json"


def _rsi(close: pd.Series, n: int = 14) -> float:
    from heatmap.indicators import _rsi as rsi
    return float(rsi(close, n).iloc[-1])


def signals(symbol: str, df: pd.DataFrame, held: bool = False) -> list[dict]:
    """One symbol's daily bars (Open, High, Low, Close, Volume; oldest first) -> its signals today."""
    df = df.dropna(subset=["Close"])
    if len(df) < 25:
        return []
    last, prev = df.iloc[-1], df.iloc[-2]
    close, out = float(last["Close"]), []
    sig = lambda kind, text, value, strong=False: out.append(
        {"symbol": symbol, "kind": kind, "text": text, "value": round(float(value), 2), "held": held, "strong": strong})
    vol, avg = float(last.get("Volume") or 0), float(df["Volume"].iloc[-21:-1].mean() or 0)
    if avg and vol / avg >= 2:
        sig("volume", f"{vol / avg:.1f}x normal volume", vol / avg, vol / avg >= 3)
    year = df.iloc[-253:-1]
    hi, lo = float(year["High"].max()), float(year["Low"].min())
    if close >= hi:
        sig("high", f"new 52-week high (${close:.2f})", close, True)
    elif close >= hi * 0.98:
        sig("near_high", f"within 2% of its 52-week high (${hi:.2f})", hi)
    if close <= lo:
        sig("low", f"new 52-week low (${close:.2f})", close, True)
    elif close <= lo * 1.02:
        sig("near_low", f"within 2% of its 52-week low (${lo:.2f})", lo)
    pc, op = float(prev["Close"]), float(last.get("Open") or 0)
    if pc and op:
        gap = (op / pc - 1) * 100
        if abs(gap) >= 3:
            sig("gap_up" if gap > 0 else "gap_down", f"gapped {gap:+.1f}% at the open", gap, abs(gap) >= 5)
    r = _rsi(df["Close"].astype(float))
    if r >= 70:
        sig("rsi_high", f"RSI {r:.0f}: overbought", r)
    elif r <= 30:
        sig("rsi_low", f"RSI {r:.0f}: oversold", r)
    return out


def refresh(now: datetime | None = None, download=None, cfg=None) -> dict:
    now = now or datetime.now()
    syms = tickers.universe()
    held = set(tickers.holdings())
    out, errors = [], []
    if syms:
        if download is None:
            import yfinance as yf

            from ..sources.market import YF_LOCK
            with YF_LOCK:
                df = yf.download(syms, period="1y", interval="1d", auto_adjust=False, progress=False, group_by="ticker", threads=True)
        else:
            df = download(syms)
        for s in syms:
            try:
                f = df[s] if isinstance(df.columns, pd.MultiIndex) else df
                out += signals(s, f, s in held)
            except Exception as e:
                errors.append(f"{s}: {str(e)[:50]}")
    asof = now.date().isoformat()
    d = {"checked": now.isoformat(timespec="seconds"), "asof": asof, "items": out, "errors": errors}
    store.write(FILE, d)
    from ..alerts import routines
    for x in out:
        if x["held"] and x["strong"]:
            routines.push({"kind": "stocks", "key": f"scr|{x['symbol']}|{x['kind']}|{asof}",
                           "title": f"{x['symbol']}: {x['text']}", "message": f"Screen as of {asof}"}, cfg, now)
    return d
