"""Markets tab: your ticker lists (Markets card + Heatmap), a quote check before adding one, and Robinhood holdings."""
import threading

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import holdings, market_lists, refresh
from ..sources import market

router = APIRouter()


@router.get("/api/holdings")
def holdings_get():
    """Portfolio card: data/holdings.json priced live."""
    return holdings.build()


class HoldingsIn(BaseModel):
    positions: list[dict]


@router.put("/api/holdings")
def holdings_put(body: HoldingsIn):
    holdings.save_positions(body.positions)
    return holdings.build()


@router.get("/api/market/lists")
def market_lists_get():
    """Your ticker lists (Markets card + Heatmap tab)."""
    return {"lists": market_lists.get()}


class ListsIn(BaseModel):
    lists: list


@router.put("/api/market/lists")
def market_lists_put(body: ListsIn):
    try:
        lists = market_lists.save(body.lists)
    except ValueError as e:
        raise HTTPException(400, str(e))
    threading.Thread(target=refresh.refresh_market, daemon=True).start()
    return {"lists": lists}


@router.get("/api/market/quote")
def market_quote(symbol: str):
    """Check a ticker exists before adding it (and show its price right away)."""
    try:
        sym = market_lists.clean_symbol(symbol)
        return market.fetch([sym])[0]
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(404, f"No quote for {symbol.upper()}. Check the ticker (Yahoo format, e.g. BRK-B, ^GSPC, BTC-USD).")
