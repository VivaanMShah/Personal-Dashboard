"""/api/heatmap routes, mounted by agent/server.py."""
from fastapi import APIRouter, HTTPException

from agent import market_lists

from . import data

router = APIRouter(prefix="/api/heatmap")


@router.get("")
def heatmap(force: bool = False):
    """Tiles for every ticker in your market lists (cached ~60s)."""
    try:
        return data.tiles(force=force)
    except Exception as e:
        raise HTTPException(502, f"Couldn't load quotes: {e}"[:200])


@router.get("/indicators")
def indicators():
    return data.catalog()


@router.get("/history/{symbol}")
def history(symbol: str, ind: str = ""):
    try:
        sym = market_lists.clean_symbol(symbol)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        return data.history(sym, [k for k in ind.split(",") if k] or None)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(502, f"Couldn't load {sym}: {e}"[:200])
