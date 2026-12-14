"""Upcoming dates that move your stocks: earnings and ex-dividend days (Yahoo Finance), FOMC decisions
(the Fed's calendar page) and anything you add in config.toml:

    [invest]
    macro = [{date = "2026-12-10", title = "CPI (November)"}]

Cached in data/events.json, refreshed twice a day. alerts(): the evening before a holding reports, and the
morning of an FOMC decision.
"""
import re
from datetime import date, datetime, timedelta

import requests

from ..config import load
from . import store, tickers

FILE = "events.json"
FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}
REFRESH_H = 12


def parse_fomc(html: str) -> list[dict]:
    """The Fed's meeting calendar -> [{date (decision day), title}]. Month cells look like "Apr/May", days "30-1*"."""
    out = []
    parts = re.split(r"<h4><a[^>]*>(\d{4}) FOMC Meetings</a></h4>", html)
    for year, body in zip(parts[1::2], parts[2::2]):
        cells = re.findall(r'fomc-meeting__(month|date)[^>]*>(?:<strong>)?([^<]*)<', body)
        month = None
        for kind, text in cells:
            text = text.strip()
            if kind == "month":
                month = text
            elif month and text:
                days = re.findall(r"\d+", text)
                months = [MONTHS.get(m.strip().lower()[:9]) or MONTHS.get(_full(m)) for m in month.split("/")]
                if not days or not months[-1]:
                    continue
                try:
                    d = date(int(year), months[-1], int(days[-1]))
                except ValueError:
                    continue
                out.append({"date": d.isoformat(), "title": "FOMC rate decision" + (" (with projections)" if "*" in text else ""),
                            "kind": "macro"})
                month = None
    return out


def _full(m: str) -> str | None:
    m = m.strip().lower()
    return next((k for k in MONTHS if k.startswith(m[:3])), None) if m else None


def fetch_fomc() -> list[dict]:
    r = requests.get(FOMC_URL, headers={"User-Agent": "Mozilla/5.0 (personal dashboard)"}, timeout=20)
    r.raise_for_status()
    return parse_fomc(r.text)


def fetch_company(symbol: str) -> list[dict]:
    import yfinance as yf

    from ..sources.market import YF_LOCK
    with YF_LOCK:
        cal = yf.Ticker(symbol).calendar or {}
    out = []
    ed = cal.get("Earnings Date") or []
    ed = ed if isinstance(ed, list) else [ed]
    if ed:
        est = cal.get("Earnings Average")
        out.append({"date": str(ed[0]), "symbol": symbol, "kind": "earnings", "title": f"{symbol} earnings",
                    "detail": f"EPS estimate {est:.2f}" if isinstance(est, (int, float)) else ""})
    if cal.get("Ex-Dividend Date"):
        out.append({"date": str(cal["Ex-Dividend Date"]), "symbol": symbol, "kind": "dividend", "title": f"{symbol} ex-dividend"})
    return out


def refresh(force: bool = False, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    d = store.read(FILE, {})
    if not force and d.get("checked") and now - datetime.fromisoformat(d["checked"]) < timedelta(hours=REFRESH_H):
        return d
    items, errors = [], []
    held = set(tickers.holdings())
    for s in tickers.universe():
        try:
            items += [{**e, "held": s in held} for e in fetch_company(s)]
        except Exception as e:
            errors.append(f"{s}: {str(e)[:60]}")
    try:
        items += fetch_fomc()
    except Exception as e:
        errors.append(f"FOMC calendar: {str(e)[:80]}")
    d = {"checked": now.isoformat(timespec="seconds"), "items": items, "errors": errors}
    store.write(FILE, d)
    return d


def upcoming(days: int = 45, today: date | None = None, cfg=None) -> list[dict]:
    """Next events, soonest first: cached company + Fed dates, plus your [invest] macro list."""
    today = today or date.today()
    cfg = cfg or load()
    items = list(store.read(FILE, {}).get("items", []))
    for m in cfg.get("invest", {}).get("macro", []) or []:
        if isinstance(m, dict) and m.get("date") and m.get("title"):
            items.append({"date": str(m["date"])[:10], "title": str(m["title"]), "kind": "macro"})
    end = today + timedelta(days=days)
    out = [e for e in items if today.isoformat() <= e["date"][:10] <= end.isoformat()]
    return sorted(out, key=lambda e: (e["date"], not e.get("held"), e.get("symbol") or ""))


def alerts(now: datetime | None = None, cfg=None):
    """Evening before a holding reports (after 5pm) and the morning of a Fed decision (after 7am)."""
    from ..alerts import routines
    now = now or datetime.now()
    tomorrow = (now.date() + timedelta(days=1)).isoformat()
    for e in upcoming(3, now.date(), cfg):
        if e["kind"] == "earnings" and e.get("held") and e["date"] == tomorrow and now.hour >= 17:
            routines.push({"kind": "stocks", "key": f"earn|{e['symbol']}|{e['date']}",
                           "title": f"{e['symbol']} reports earnings tomorrow ({e['date']})",
                           "message": e.get("detail") or "Earnings tomorrow"}, cfg, now)
        if e["kind"] == "macro" and e["date"] == now.date().isoformat() and now.hour >= 7:
            routines.push({"kind": "stocks", "key": f"macro|{e['title']}|{e['date']}",
                           "title": f"Today: {e['title']}", "message": f"{e['title']} on {e['date']}"}, cfg, now)
