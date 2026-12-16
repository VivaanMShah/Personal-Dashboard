"""Research desk routes (Markets tab) plus agent notes and your own alerts.

GET  /api/invest/status            what ran when, last errors
GET  /api/invest/news              breaking stories tagged with your tickers
GET  /api/invest/events            earnings, ex-dividend, FOMC and your macro dates
GET  /api/invest/filings           recent SEC filings
GET  /api/invest/screens           today's unusual moves
GET  /api/invest/risk              portfolio risk checks
POST /api/invest/refresh/{what}    re-run screens | risk | filings | events now
GET/POST /api/invest/ideas         trade ideas + scorecard / add one;  PATCH, DELETE /api/invest/ideas/{id}
GET/POST /api/alerts/custom        your alerts and reminders;  DELETE /api/alerts/custom/{id}
GET  /api/notes                    agent notes;  GET, DELETE /api/notes/{id}
POST /api/jobs                     start a Hermes job (research, earnings_preview/recap, weekly, ideas, plan, draft)
"""

import threading

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import alerts, breaking
from ..hermes import jobs
from . import ideas, loop, market

router = APIRouter()


@router.get("/api/invest/status")
def status():
    return {
        "loop": {k: {kk: vv for kk, vv in v.items() if kk != "at_ts"} for k, v in loop.STATUS.items()},
        "jobs": jobs.status(),
        "universe": market.universe(),
        "holdings": market.holdings(),
    }


@router.get("/api/invest/news")
def news(symbol: str = ""):
    held = set(market.holdings())
    rows = [i for i in breaking.get()["items"] if i.get("tickers")]
    if symbol:
        rows = [i for i in rows if symbol.upper() in i["tickers"]]
    return {
        "items": [
            {
                **{
                    k: i.get(k)
                    for k in (
                        "id",
                        "title",
                        "why",
                        "score",
                        "found",
                        "tickers",
                        "link",
                        "permalink",
                        "sub",
                        "confirmed",
                        "cat",
                    )
                },
                "held": [t for t in i["tickers"] if t in held],
            }
            for i in rows[:40]
        ]
    }


@router.get("/api/invest/events")
def events_list(days: int = 45):
    d = market.read(market.EVENTS, {})
    return {
        "items": market.upcoming(min(max(days, 1), 120)),
        "checked": d.get("checked"),
        "errors": d.get("errors", []),
    }


@router.get("/api/invest/filings")
def filings_list():
    return market.read(market.FILINGS, {"items": []})


@router.get("/api/invest/screens")
def screens_list():
    return market.read(market.SCREENS, {"items": []})


@router.get("/api/invest/risk")
def risk_get():
    return market.read(ideas.RISK, {})


RUNNERS = {
    "screens": lambda: market.refresh_screens(),
    "risk": lambda: ideas.refresh(),
    "filings": lambda: market.refresh_filings(),
    "events": lambda: market.refresh_events(force=True),
}


@router.post("/api/invest/refresh/{what}")
def refresh(what: str):
    if what not in RUNNERS:
        raise HTTPException(404, "unknown check")
    threading.Thread(target=loop._run, args=(what, RUNNERS[what]), daemon=True).start()
    return {"started": what}


# ---- trade ideas ----
class IdeaIn(BaseModel):
    symbol: str
    direction: str = "long"
    thesis: str
    entry: float | None = None
    entry_rule: str | None = None
    stop: float | None = None
    target: float | None = None
    review: str | None = None
    links: list[str] = []


@router.get("/api/invest/ideas")
def ideas_list():
    rows = ideas.all_ideas()
    return {"ideas": list(reversed(rows)), "scorecard": ideas.scorecard(rows)}


@router.post("/api/invest/ideas")
def ideas_add(i: IdeaIn):
    try:
        return ideas.add({**i.model_dump(), "source": "you"})
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


@router.patch("/api/invest/ideas/{idea_id}")
def ideas_patch(idea_id: int, changes: dict):
    try:
        return ideas.update(idea_id, changes)
    except KeyError:
        raise HTTPException(404, "no such idea")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/invest/ideas/{idea_id}")
def ideas_delete(idea_id: int):
    if not ideas.delete(idea_id):
        raise HTTPException(404, "no such idea")
    return {"ok": True}


# ---- your alerts ----
class AlertIn(BaseModel):
    kind: str  # price | move | reminder
    symbol: str | None = None
    op: str | None = None
    value: float | None = None
    pct: float | None = None
    title: str | None = None
    at: str | None = None
    note: str = ""


@router.get("/api/alerts/custom")
def custom_list():
    return {
        "items": list(reversed(alerts.all_alerts())),
        "text": {a["id"]: alerts.describe(a) for a in alerts.all_alerts()},
    }


@router.post("/api/alerts/custom")
def custom_add(a: AlertIn):
    try:
        if a.kind == "price":
            return alerts.add_price(a.symbol, a.op or "above", a.value, a.note)
        if a.kind == "move":
            return alerts.add_move(a.symbol, a.pct, a.op or "either", a.note)
        if a.kind == "reminder":
            return alerts.add_reminder(a.title, a.at, a.note)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    raise HTTPException(400, "kind must be price, move or reminder")


@router.delete("/api/alerts/custom/{alert_id}")
def custom_delete(alert_id: int):
    if not alerts.delete(alert_id):
        raise HTTPException(404, "no such alert")
    return {"ok": True}


# ---- agent notes and jobs ----
@router.get("/api/notes")
def notes_list():
    return {"notes": jobs.notes(), "jobs": jobs.status()}


@router.get("/api/notes/{nid}")
def note_get(nid: str):
    try:
        return jobs.get(nid)
    except (KeyError, OSError):
        raise HTTPException(404, "no such note")


@router.delete("/api/notes/{nid}")
def note_delete(nid: str):
    try:
        return {"ok": jobs.delete(nid)}
    except KeyError:
        raise HTTPException(404, "no such note")


class JobIn(BaseModel):
    kind: str
    symbol: str | None = None
    email: dict | None = None


@router.post("/api/jobs")
def job_start(j: JobIn):
    if j.kind not in jobs.KINDS:
        raise HTTPException(400, f"kind must be one of {', '.join(jobs.KINDS)}")
    sym = ""
    if j.kind in ("research", "earnings_preview", "earnings_recap"):
        from ..markets import clean_symbol

        try:
            sym = clean_symbol(j.symbol)
        except ValueError as e:
            raise HTTPException(400, str(e))
    if j.kind == "draft":
        e = j.email or {}
        if not e.get("title") and not e.get("from"):
            raise HTTPException(400, "which email?")
        j.email = {k: str(e.get(k) or "")[:2000] for k in ("from", "title", "date", "summary", "snippet")}
    return jobs.submit(j.kind, sym, j.email, notify=j.kind != "draft")
