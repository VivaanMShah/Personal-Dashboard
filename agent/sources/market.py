"""Quotes from Yahoo Finance via yfinance (no API key)."""
import logging
import threading

import pandas as pd
import yfinance as yf

logging.getLogger("yfinance").setLevel(logging.CRITICAL)

# yfinance keeps global state during a download; two at once can swap results. Everyone downloads through this.
YF_LOCK = threading.Lock()

NAMES = {
    "^GSPC": "S&P 500", "^IXIC": "Nasdaq", "^DJI": "Dow", "^RUT": "Russell 2000",
    "^VIX": "VIX", "^TNX": "10Y yield", "DX-Y.NYB": "Dollar idx", "CL=F": "WTI oil",
    "GC=F": "Gold", "BTC-USD": "Bitcoin",
}


def fetch(symbols):
    if not symbols:
        return []
    with YF_LOCK:
        df = yf.download(symbols, period="5d", interval="1d", progress=False, auto_adjust=False, group_by="ticker", threads=True)
    out = []
    for s in symbols:
        try:
            closes = (df[s]["Close"] if isinstance(df.columns, pd.MultiIndex) else df["Close"]).dropna()
            if len(closes) < 2:
                continue
            last, prev = float(closes.iloc[-1]), float(closes.iloc[-2])
            out.append({
                "symbol": s, "name": NAMES.get(s, s), "price": round(last, 2),
                "change_pct": round((last / prev - 1) * 100, 2),
                "asof": str(closes.index[-1].date()),
            })
        except Exception:
            continue
    if not out:
        raise RuntimeError("no quotes returned (Yahoo down or rate limited)")
    return out
