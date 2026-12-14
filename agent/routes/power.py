"""Agent on/off from any of your devices.

GET  /api/power   {model: {state, ...}, bot: {state, bots}}
POST /api/power   {what: model|bot|all, on: bool, force?: bool}, needs the header `X-Dash: 1`
The header can't be sent by another website without a CORS preflight (which this server never answers), so a page you
happen to visit can't flip the switch. Who can reach the server at all is up to Tailscale: your own devices only.
"""
from typing import Literal

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from .. import power
from ..config import load

router = APIRouter()


class PowerIn(BaseModel):
    what: Literal["model", "bot", "all"] = "all"
    on: bool
    force: bool = False


@router.get("/api/power")
def get_power():
    return power.status(load())


@router.post("/api/power")
def set_power(body: PowerIn, x_dash: str | None = Header(None)):
    if x_dash != "1":
        raise HTTPException(403, "Missing X-Dash header")
    return power.switch(load(), body.what, body.on, body.force)
