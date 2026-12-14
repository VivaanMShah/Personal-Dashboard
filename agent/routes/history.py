"""History + second brain: search everything the dashboard has seen, the portfolio equity curve, daily trends, on-this-day."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import history

router = APIRouter()


@router.get("/api/history/search")
def search(q: str, kinds: str = "", limit: int = 20, since: str = ""):
    return {"q": q, "results": history.search(q, [k for k in kinds.split(",") if k] or None, min(max(limit, 1), 50), since or None)}


@router.get("/api/history/item/{item_id}")
def item(item_id: int):
    it = history.get(item_id)
    if not it:
        raise HTTPException(404, "not found")
    return it


@router.get("/api/history/portfolio")
def portfolio(days: int = 90):
    return {"points": history.portfolio_series(min(max(days, 1), 730))}


@router.get("/api/history/daily")
def daily(metric: str, days: int = 90):
    return {"metric": metric, "points": history.daily_series(metric, min(max(days, 1), 730))}


@router.get("/api/history/on_this_day")
def on_this_day():
    return {"items": history.on_this_day()}


@router.get("/api/history/stats")
def stats():
    return history.stats()


@router.post("/api/history/capture")
def capture():
    return history.capture()


class AskIn(BaseModel):
    q: str


@router.post("/api/brain/ask")
def ask(body: AskIn):
    """Second brain: keyword search over history, then the local model answers from the top matches (with sources)."""
    from ..brain import ask as brain_ask
    return brain_ask(body.q)
