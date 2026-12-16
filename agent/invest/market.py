"""Tiny JSON-file helpers shared by the invest modules (one file per feature in data/)."""

import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

import pandas as pd
import requests

from ..config import DATA, load

# ---- Tiny JSON-file helpers shared by the invest modules (one file per feature in data/).
_LOCK = threading.RLock()


def read(name: str, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except Exception:
        return default


def write(name: str, value) -> None:
    with _LOCK:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = DATA / (name + ".tmp")
        tmp.write_text(json.dumps(value, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, DATA / name)


def lock():
    return _LOCK


# ---- Which stocks you care about (holdings + watchlists) and spotting them in a headline.
ALIASES = {
    "NVDA": ["nvidia"],
    "AAPL": ["apple"],
    "MSFT": ["microsoft"],
    "GOOGL": ["google", "alphabet"],
    "GOOG": ["google", "alphabet"],
    "AMD": ["advanced micro devices"],
    "INTC": ["intel"],
    "TSLA": ["tesla"],
    "AMZN": ["amazon"],
    "META": ["meta platforms"],
    "SOFI": ["sofi"],
    "RKLB": ["rocket lab"],
    "INTR": ["inter&co", "inter & co"],
    "SPY": ["s&p 500", "spdr s&p"],
    "QQQ": ["nasdaq 100", "nasdaq-100"],
    "FITB": ["fifth third"],
    "PSIX": ["power solutions international"],
}
SUFFIX = re.compile(
    r"[,.]?\s+(inc|incorporated|corp|corporation|co|company|holdings?|group|ltd|limited|plc|n\.?v|s\.?a|"
    r"class [a-c]|technologies|technology|usa|trust|etf|common stock)\.?\b.*$",
    re.I,
)


def holdings() -> list[str]:
    try:
        d = json.loads((DATA / "holdings.json").read_text(encoding="utf-8"))
        return [p["symbol"] for p in d.get("positions", []) if p.get("symbol")]
    except Exception:
        return []


def watchlist() -> list[str]:
    """Every symbol in your lists except the first (indices & macro)."""
    try:
        from .. import markets

        lists = markets.get()
        return [s for l in lists[1:] for s in l["symbols"]]
    except Exception:
        return []


def stocks(symbols) -> list[str]:
    """Plain tickers only (no ^GSPC, futures, FX or crypto pairs), in order, no repeats."""
    seen, out = set(), []
    for s in symbols:
        if re.fullmatch(r"[A-Z][A-Z.]{0,5}", s or "") and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def universe() -> list[str]:
    """Holdings first, then watchlist stocks."""
    return stocks(holdings() + watchlist())


def names(symbol: str) -> list[str]:
    out = list(ALIASES.get(symbol, []))
    extra = (load().get("invest", {}).get("aliases") or {}).get(symbol)
    out += [extra] if isinstance(extra, str) else list(extra or [])
    try:
        from agent import heatmap

        full = (heatmap.info(symbol).get("name") or "").strip()
    except Exception:
        full = ""
    short = SUFFIX.sub("", full).strip(" ,.&-").lower()
    # a short one-word name ("inter", "amd") would match ordinary words; the symbol covers those
    if short and short != symbol.lower() and (len(short) >= 6 or " " in short):
        out.append(short)
    return [n.lower() for n in dict.fromkeys(out) if n]


def tag(text: str, universe_: list[str], name_fn=names) -> list[str]:
    """Tickers from `universe_` that `text` is about."""
    hits = []
    low = (text or "").lower()
    for s in universe_:
        if re.search(rf"(?<![A-Za-z0-9])\$?{re.escape(s)}(?![A-Za-z0-9])", text or ""):
            hits.append(s)
            continue
        if any(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", low) for n in name_fn(s)):
            hits.append(s)
    return hits


# ---- Latest prices for a handful of symbols, cached a minute so several checks share one Yahoo call.
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()
TTL = 60


def get(symbols, fetch=None) -> dict[str, dict]:
    """{symbol: {price, change_pct, asof}} for the symbols Yahoo answered."""
    symbols = sorted(set(symbols))
    now = time.time()
    with _lock:
        fresh = {s: _cache[s][1] for s in symbols if s in _cache and now - _cache[s][0] < TTL}
    need = [s for s in symbols if s not in fresh]
    if need:
        if fetch is None:
            from ..sources import fetch_market as fetch
        try:
            got = {q["symbol"]: q for q in fetch(need)}
        except Exception:
            got = {}
        with _lock:
            for s, q in got.items():
                _cache[s] = (now, q)
        fresh.update(got)
    return fresh


# ---- Upcoming dates that move your stocks: earnings and ex-dividend days (Yahoo Finance), FOMC decisions
EVENTS = "events.json"
FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        1,
    )
}
REFRESH_H = 12


def parse_fomc(html: str) -> list[dict]:
    """The Fed's meeting calendar -> [{date (decision day), title}]. Month cells look like "Apr/May", days "30-1*"."""
    out = []
    parts = re.split(r"<h4><a[^>]*>(\d{4}) FOMC Meetings</a></h4>", html)
    for year, body in zip(parts[1::2], parts[2::2]):
        cells = re.findall(r"fomc-meeting__(month|date)[^>]*>(?:<strong>)?([^<]*)<", body)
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
                out.append(
                    {
                        "date": d.isoformat(),
                        "title": "FOMC rate decision" + (" (with projections)" if "*" in text else ""),
                        "kind": "macro",
                    }
                )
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

    from ..sources import YF_LOCK

    with YF_LOCK:
        cal = yf.Ticker(symbol).calendar or {}
    out = []
    ed = cal.get("Earnings Date") or []
    ed = ed if isinstance(ed, list) else [ed]
    if ed:
        est = cal.get("Earnings Average")
        out.append(
            {
                "date": str(ed[0]),
                "symbol": symbol,
                "kind": "earnings",
                "title": f"{symbol} earnings",
                "detail": f"EPS estimate {est:.2f}" if isinstance(est, (int, float)) else "",
            }
        )
    if cal.get("Ex-Dividend Date"):
        out.append(
            {
                "date": str(cal["Ex-Dividend Date"]),
                "symbol": symbol,
                "kind": "dividend",
                "title": f"{symbol} ex-dividend",
            }
        )
    return out


def refresh_events(force: bool = False, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    d = read(EVENTS, {})
    if not force and d.get("checked") and now - datetime.fromisoformat(d["checked"]) < timedelta(hours=REFRESH_H):
        return d
    items, errors = [], []
    held = set(holdings())
    for s in universe():
        try:
            items += [{**e, "held": s in held} for e in fetch_company(s)]
        except Exception as e:
            errors.append(f"{s}: {str(e)[:60]}")
    try:
        items += fetch_fomc()
    except Exception as e:
        errors.append(f"FOMC calendar: {str(e)[:80]}")
    d = {"checked": now.isoformat(timespec="seconds"), "items": items, "errors": errors}
    write(EVENTS, d)
    return d


def upcoming(days: int = 45, today: date | None = None, cfg=None) -> list[dict]:
    """Next events, soonest first: cached company + Fed dates, plus your [invest] macro list."""
    today = today or date.today()
    cfg = cfg or load()
    items = list(read(EVENTS, {}).get("items", []))
    for m in cfg.get("invest", {}).get("macro", []) or []:
        if isinstance(m, dict) and m.get("date") and m.get("title"):
            items.append({"date": str(m["date"])[:10], "title": str(m["title"]), "kind": "macro"})
    end = today + timedelta(days=days)
    out = [e for e in items if today.isoformat() <= e["date"][:10] <= end.isoformat()]
    return sorted(out, key=lambda e: (e["date"], not e.get("held"), e.get("symbol") or ""))


def alerts(now: datetime | None = None, cfg=None):
    """Evening before a holding reports (after 5pm) and the morning of a Fed decision (after 7am)."""
    from .. import alerts

    now = now or datetime.now()
    tomorrow = (now.date() + timedelta(days=1)).isoformat()
    for e in upcoming(3, now.date(), cfg):
        if e["kind"] == "earnings" and e.get("held") and e["date"] == tomorrow and now.hour >= 17:
            alerts.push(
                {
                    "kind": "stocks",
                    "key": f"earn|{e['symbol']}|{e['date']}",
                    "title": f"{e['symbol']} reports earnings tomorrow ({e['date']})",
                    "message": e.get("detail") or "Earnings tomorrow",
                },
                cfg,
                now,
            )
        if e["kind"] == "macro" and e["date"] == now.date().isoformat() and now.hour >= 7:
            alerts.push(
                {
                    "kind": "stocks",
                    "key": f"macro|{e['title']}|{e['date']}",
                    "title": f"Today: {e['title']}",
                    "message": f"{e['title']} on {e['date']}",
                },
                cfg,
                now,
            )


# ---- New SEC filings for your stocks, from SEC EDGAR's free JSON (no key).
FILINGS = "filings.json"
TICKERS_FILE = "sec_tickers.json"
FORMS = {"8-K", "10-Q", "10-K", "6-K", "20-F", "S-1", "S-3", "SC 13D", "SC 13G", "SC 13D/A", "SC 13G/A", "4"}
ITEMS = {
    "1.01": "signed a major agreement",
    "1.02": "ended a major agreement",
    "1.03": "bankruptcy",
    "2.01": "completed an acquisition or sale",
    "2.02": "results of operations (earnings)",
    "2.03": "took on debt",
    "2.05": "restructuring / layoffs",
    "2.06": "impairment",
    "3.01": "listing problem",
    "3.02": "sold unregistered shares",
    "4.01": "changed auditor",
    "4.02": "past financials can't be relied on",
    "5.02": "executive or director change",
    "5.03": "changed bylaws",
    "5.07": "shareholder vote results",
    "7.01": "Reg FD disclosure",
    "8.01": "other events",
    "9.01": "financial statements and exhibits",
}
CODES = {
    "P": "bought",
    "S": "sold",
    "A": "was awarded",
    "M": "exercised options for",
    "F": "gave up for taxes",
    "G": "gifted",
    "D": "returned",
}
DAYS = 14


def _ua(cfg=None) -> dict:
    ua = (cfg or load()).get("invest", {}).get("sec_user_agent") or "personal-dashboard/1.0 (personal use)"
    return {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}


def cik_map(cfg=None) -> dict[str, int]:
    d = read(TICKERS_FILE, {})
    if d.get("at", 0) > time.time() - 7 * 86400 and d.get("map"):
        return d["map"]
    r = requests.get("https://www.sec.gov/files/company_tickers.json", headers=_ua(cfg), timeout=20)
    r.raise_for_status()
    m = {v["ticker"].upper(): int(v["cik_str"]) for v in r.json().values()}
    write(TICKERS_FILE, {"at": time.time(), "map": m})
    return m


def recent(sub: dict, symbol: str, cik: int, since: date) -> list[dict]:
    """A company's submissions JSON -> the watched filings since `since`."""
    r = (sub.get("filings") or {}).get("recent") or {}
    out = []
    for i, form in enumerate(r.get("form", [])):
        when = r["filingDate"][i]
        if form not in FORMS or when < since.isoformat():
            continue
        acc = r["accessionNumber"][i]
        doc = r["primaryDocument"][i]
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}"
        items = [x.strip() for x in (r.get("items", [""] * (i + 1))[i] or "").split(",") if x.strip()]
        what = ", ".join(ITEMS.get(x, x) for x in items if x != "9.01") if form == "8-K" else ""
        out.append(
            {
                "symbol": symbol,
                "form": form,
                "date": when,
                "url": url,
                "accession": acc,
                "doc": doc,
                "summary": what
                or {
                    "10-Q": "quarterly report",
                    "10-K": "annual report",
                    "6-K": "foreign issuer report",
                    "20-F": "annual report (foreign)",
                    "4": "insider trade",
                }.get(form, form),
            }
        )
    return out


def parse_form4(xml_text: str) -> str:
    """Form 4 XML -> "Jensen Huang (CEO) sold 120,000 sh at $180.10 ($21.6M)"."""
    root = ET.fromstring(xml_text)
    name = (root.findtext(".//reportingOwner/reportingOwnerId/rptOwnerName") or "An insider").strip()
    rel = root.find(".//reportingOwner/reportingOwnerRelationship")
    title = ""
    if rel is not None:
        title = (
            rel.findtext("officerTitle")
            or ("Director" if (rel.findtext("isDirector") or "").strip() in ("1", "true") else "")
        ).strip()
    parts = []
    for t in root.findall(".//nonDerivativeTable/nonDerivativeTransaction"):
        code = (t.findtext(".//transactionCoding/transactionCode") or "").strip()
        sh = float(t.findtext(".//transactionAmounts/transactionShares/value") or 0)
        px = float(t.findtext(".//transactionAmounts/transactionPricePerShare/value") or 0)
        if sh:
            parts.append((code, sh, px))
    if not parts:
        return f"{name}{f' ({title})' if title else ''} filed an insider report (options or other)"
    code = max(set(p[0] for p in parts), key=lambda c: sum(p[1] for p in parts if p[0] == c))
    sh = sum(p[1] for p in parts if p[0] == code)
    val = sum(p[1] * p[2] for p in parts if p[0] == code)
    px = val / sh if sh else 0
    money = f" (${val / 1e6:.1f}M)" if val >= 1e6 else (f" (${val:,.0f})" if val else "")
    return (
        f"{name}{f' ({title})' if title else ''} {CODES.get(code, 'traded')} {sh:,.0f} sh"
        + (f" at ${px:,.2f}" if px else "")
        + money
    )


def _form4_text(f: dict, cfg) -> str:
    doc = re.sub(r"^xsl[^/]+/", "", f["doc"])
    url = f["url"].rsplit("/", 1)[0] + "/" + doc
    r = requests.get(url, headers=_ua(cfg), timeout=20)
    r.raise_for_status()
    return parse_form4(r.text)


def refresh_filings(cfg=None, now: datetime | None = None) -> dict:
    cfg, now = cfg or load(), now or datetime.now()
    old = read(FILINGS, {})
    known = {f["accession"]: f for f in old.get("items", [])}
    since = now.date() - timedelta(days=DAYS)
    items, errors = [], []
    try:
        ciks = cik_map(cfg)
    except Exception as e:
        d = {
            **old,
            "checked": now.isoformat(timespec="seconds"),
            "errors": [f"SEC EDGAR: {str(e)[:120]} (set [invest] sec_user_agent to your name and email)"],
        }
        write(FILINGS, d)
        return d
    held = set(holdings())
    for s in universe():
        cik = ciks.get(s) or ciks.get(s.replace(".", "-"))
        if not cik:
            continue
        try:
            r = requests.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers=_ua(cfg), timeout=20)
            r.raise_for_status()
            for f in recent(r.json(), s, cik, since):
                if f["accession"] in known:
                    items.append(known[f["accession"]])
                    continue
                if f["form"] == "4":
                    try:
                        f["summary"] = _form4_text(f, cfg)
                    except Exception:
                        pass
                    time.sleep(0.15)  # SEC: stay well under 10 requests a second
                f.update(
                    held=s in held, found=now.isoformat(timespec="seconds"), new=bool(old.get("items") is not None)
                )
                items.append(f)
            time.sleep(0.15)
        except Exception as e:
            errors.append(f"{s}: {str(e)[:60]}")
    items.sort(key=lambda f: (f["date"], f.get("found", "")), reverse=True)
    d = {"checked": now.isoformat(timespec="seconds"), "items": items[:150], "errors": errors}
    write(FILINGS, d)
    for f in items:
        if f.get("new") and f.get("held") and f["accession"] not in known and _worth_alert(f):
            from .. import alerts

            alerts.push(
                {
                    "kind": "stocks",
                    "key": f"sec|{f['accession']}",
                    "title": f"{f['symbol']} filed a {f['form']}",
                    "message": f"{f['summary']} (filed {f['date']})",
                    "url": f["url"],
                },
                cfg,
                now,
            )
    return d


def _worth_alert(f: dict) -> bool:
    """8-Ks (other than routine exhibits), share sales, big stakes, and insiders buying or selling on the market."""
    if f["form"] == "4":
        return " bought " in f["summary"] or " sold " in f["summary"]
    return f["form"] in ("8-K", "S-1", "S-3", "SC 13D", "SC 13D/A")


# ---- Daily screens over your holdings and watchlist: what's unusual today.
SCREENS = "screens.json"


def _rsi(close: pd.Series, n: int = 14) -> float:
    from agent.indicators import _rsi as rsi

    return float(rsi(close, n).iloc[-1])


def signals(symbol: str, df: pd.DataFrame, held: bool = False) -> list[dict]:
    """One symbol's daily bars (Open, High, Low, Close, Volume; oldest first) -> its signals today."""
    df = df.dropna(subset=["Close"])
    if len(df) < 25:
        return []
    last, prev = df.iloc[-1], df.iloc[-2]
    close, out = float(last["Close"]), []
    sig = lambda kind, text, value, strong=False: out.append(
        {"symbol": symbol, "kind": kind, "text": text, "value": round(float(value), 2), "held": held, "strong": strong}
    )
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


def refresh_screens(now: datetime | None = None, download=None, cfg=None) -> dict:
    now = now or datetime.now()
    syms = universe()
    held = set(holdings())
    out, errors = [], []
    if syms:
        if download is None:
            import yfinance as yf

            from ..sources import YF_LOCK

            with YF_LOCK:
                df = yf.download(
                    syms, period="1y", interval="1d", auto_adjust=False, progress=False, group_by="ticker", threads=True
                )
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
    write(SCREENS, d)
    from .. import alerts

    for x in out:
        if x["held"] and x["strong"]:
            alerts.push(
                {
                    "kind": "stocks",
                    "key": f"scr|{x['symbol']}|{x['kind']}|{asof}",
                    "title": f"{x['symbol']}: {x['text']}",
                    "message": f"Screen as of {asof}",
                },
                cfg,
                now,
            )
    return d


# ---- Discovery: stocks from the whole US market, not just your holdings and watchlist.
YAHOO_SCREENS = {
    "undervalued_growth_stocks": "undervalued growth",
    "undervalued_large_caps": "undervalued large cap",
    "growth_technology_stocks": "growth tech",
    "most_actives": "most active",
    "day_gainers": "big gainer today",
    "day_losers": "big loser today",
    "small_cap_gainers": "small-cap gainer",
}
MIN_CAP = 2e9
MIN_PRICE = 5
_discover_cache: dict = {}
DISCOVER_TTL = 3 * 3600


def _pull(name: str, count: int = 40) -> list[dict]:
    import yfinance as yf

    return (yf.screen(name, count=count) or {}).get("quotes", [])


def _rating(q) -> float | None:
    r = str(q.get("averageAnalystRating") or "").split(" ")[0]
    try:
        return float(r)  # 1 = strong buy ... 5 = sell
    except ValueError:
        return None


def candidates(limit: int = 25, pull=None, mine: set | None = None) -> list[dict]:
    """Best-looking names across the market right now, with why each one showed up."""
    key = ("c", limit)
    hit = _discover_cache.get(key)
    if hit and time.time() - hit[0] < DISCOVER_TTL and pull is None:
        return hit[1]
    pull = pull or _pull
    if mine is None:
        try:
            mine = set(universe())
        except Exception:
            mine = set()
    rows: dict[str, dict] = {}
    for scr, label in YAHOO_SCREENS.items():
        try:
            quotes = pull(scr)
        except Exception:
            continue
        for q in quotes:
            s = q.get("symbol") or ""
            if q.get("quoteType") != "EQUITY" or "." in s or "-" in s and not s.endswith(("-A", "-B")):
                continue
            cap, price = q.get("marketCap") or 0, q.get("regularMarketPrice") or 0
            if cap < MIN_CAP or price < MIN_PRICE:
                continue
            r = rows.setdefault(
                s,
                {
                    "symbol": s,
                    "name": q.get("shortName") or q.get("longName") or s,
                    "price": round(price, 2),
                    "change_pct": round(q.get("regularMarketChangePercent") or 0, 2),
                    "market_cap": cap,
                    "pe": q.get("trailingPE"),
                    "fwd_pe": q.get("forwardPE"),
                    "rating": _rating(q),
                    "year_pct": q.get("fiftyTwoWeekChangePercent"),
                    "why": [],
                    "yours": s in mine,
                },
            )
            if label not in r["why"]:
                r["why"].append(label)
    out = list(rows.values())
    for r in out:
        sc = 1.0 * len(r["why"])
        sc += 1.0 if any(w.startswith("undervalued") for w in r["why"]) else 0
        sc += (3 - r["rating"]) * 0.6 if r["rating"] else 0
        if r["fwd_pe"] and 0 < r["fwd_pe"] < 25:
            sc += 0.5
        if r["why"] == ["big loser today"] or r["why"] == ["most active"]:
            sc -= 0.8  # a single noisy reason isn't much of a lead
        r["score"] = round(sc, 2)
    out.sort(key=lambda r: -r["score"])
    out = out[:limit]
    if pull is _pull:
        _discover_cache[key] = (time.time(), out)
    return out


def brief(rows: list[dict]) -> str:
    """Lines for a prompt."""

    def f(v, nd=1):
        return "-" if v is None else f"{v:.{nd}f}"

    return "\n".join(
        f"- {r['symbol']} ({r['name']}): ${r['price']} ({r['change_pct']:+.2f}% today), cap ${r['market_cap'] / 1e9:.0f}B, "
        f"P/E {f(r['pe'])}, fwd {f(r['fwd_pe'])}, analysts {f(r['rating'])}/5 (1=strong buy), 1y {f(r['year_pct'])}%; "
        f"why: {', '.join(r['why'])}{' [already yours]' if r['yours'] else ''}"
        for r in rows
    )
