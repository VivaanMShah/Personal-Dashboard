"""New SEC filings for your stocks, from SEC EDGAR's free JSON (no key).

Watches 8-K (material events), 10-Q/10-K, 6-K/20-F (foreign filers like INTR), S-1/S-3 (share sales),
SC 13D/G (big stakes) and Form 4 (insider trades). An 8-K's item numbers become plain words; a Form 4 is
read for who traded, buy or sell, shares and price. Saved to data/filings.json; checked hourly.

The SEC asks automated clients to say who they are. Set `[invest] sec_user_agent = "Your Name you@example.com"`
in config.toml; without it a generic name is sent, which the SEC may refuse (the card then says so).
"""
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

import requests

from ..config import load
from . import store, tickers

FILE = "filings.json"
TICKERS_FILE = "sec_tickers.json"
FORMS = {"8-K", "10-Q", "10-K", "6-K", "20-F", "S-1", "S-3", "SC 13D", "SC 13G", "SC 13D/A", "SC 13G/A", "4"}
ITEMS = {"1.01": "signed a major agreement", "1.02": "ended a major agreement", "1.03": "bankruptcy",
         "2.01": "completed an acquisition or sale", "2.02": "results of operations (earnings)",
         "2.03": "took on debt", "2.05": "restructuring / layoffs", "2.06": "impairment",
         "3.01": "listing problem", "3.02": "sold unregistered shares", "4.01": "changed auditor",
         "4.02": "past financials can't be relied on", "5.02": "executive or director change",
         "5.03": "changed bylaws", "5.07": "shareholder vote results", "7.01": "Reg FD disclosure",
         "8.01": "other events", "9.01": "financial statements and exhibits"}
CODES = {"P": "bought", "S": "sold", "A": "was awarded", "M": "exercised options for", "F": "gave up for taxes",
         "G": "gifted", "D": "returned"}
DAYS = 14


def _ua(cfg=None) -> dict:
    ua = (cfg or load()).get("invest", {}).get("sec_user_agent") or "personal-dashboard/1.0 (personal use)"
    return {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}


def cik_map(cfg=None) -> dict[str, int]:
    d = store.read(TICKERS_FILE, {})
    if d.get("at", 0) > time.time() - 7 * 86400 and d.get("map"):
        return d["map"]
    r = requests.get("https://www.sec.gov/files/company_tickers.json", headers=_ua(cfg), timeout=20)
    r.raise_for_status()
    m = {v["ticker"].upper(): int(v["cik_str"]) for v in r.json().values()}
    store.write(TICKERS_FILE, {"at": time.time(), "map": m})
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
        out.append({"symbol": symbol, "form": form, "date": when, "url": url, "accession": acc, "doc": doc,
                    "summary": what or {"10-Q": "quarterly report", "10-K": "annual report", "6-K": "foreign issuer report",
                                        "20-F": "annual report (foreign)", "4": "insider trade"}.get(form, form)})
    return out


def parse_form4(xml_text: str) -> str:
    """Form 4 XML -> "Jensen Huang (CEO) sold 120,000 sh at $180.10 ($21.6M)"."""
    root = ET.fromstring(xml_text)
    name = (root.findtext(".//reportingOwner/reportingOwnerId/rptOwnerName") or "An insider").strip()
    rel = root.find(".//reportingOwner/reportingOwnerRelationship")
    title = ""
    if rel is not None:
        title = (rel.findtext("officerTitle") or ("Director" if (rel.findtext("isDirector") or "").strip() in ("1", "true") else "")).strip()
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
    return (f"{name}{f' ({title})' if title else ''} {CODES.get(code, 'traded')} {sh:,.0f} sh"
            + (f" at ${px:,.2f}" if px else "") + money)


def _form4_text(f: dict, cfg) -> str:
    doc = re.sub(r"^xsl[^/]+/", "", f["doc"])
    url = f["url"].rsplit("/", 1)[0] + "/" + doc
    r = requests.get(url, headers=_ua(cfg), timeout=20)
    r.raise_for_status()
    return parse_form4(r.text)


def refresh(cfg=None, now: datetime | None = None) -> dict:
    cfg, now = cfg or load(), now or datetime.now()
    old = store.read(FILE, {})
    known = {f["accession"]: f for f in old.get("items", [])}
    since = now.date() - timedelta(days=DAYS)
    items, errors = [], []
    try:
        ciks = cik_map(cfg)
    except Exception as e:
        d = {**old, "checked": now.isoformat(timespec="seconds"),
             "errors": [f"SEC EDGAR: {str(e)[:120]} (set [invest] sec_user_agent to your name and email)"]}
        store.write(FILE, d)
        return d
    held = set(tickers.holdings())
    for s in tickers.universe():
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
                f.update(held=s in held, found=now.isoformat(timespec="seconds"), new=bool(old.get("items") is not None))
                items.append(f)
            time.sleep(0.15)
        except Exception as e:
            errors.append(f"{s}: {str(e)[:60]}")
    items.sort(key=lambda f: (f["date"], f.get("found", "")), reverse=True)
    d = {"checked": now.isoformat(timespec="seconds"), "items": items[:150], "errors": errors}
    store.write(FILE, d)
    for f in items:
        if f.get("new") and f.get("held") and f["accession"] not in known and _worth_alert(f):
            from ..alerts import routines
            routines.push({"kind": "stocks", "key": f"sec|{f['accession']}", "title": f"{f['symbol']} filed a {f['form']}",
                           "message": f"{f['summary']} (filed {f['date']})", "url": f["url"]}, cfg, now)
    return d


def _worth_alert(f: dict) -> bool:
    """8-Ks (other than routine exhibits), share sales, big stakes, and insiders buying or selling on the market."""
    if f["form"] == "4":
        return " bought " in f["summary"] or " sold " in f["summary"]
    return f["form"] in ("8-K", "S-1", "S-3", "SC 13D", "SC 13D/A")
