"""Autopilot (agent/autopilot.py): its feed, Today layout, and controls.

GET  /api/autopilot                 feed (newest first), layout, last think, settings, today's usage vs caps
POST /api/autopilot/think           look around now (runs the rules + model on whatever is pending)
POST /api/autopilot/seen            the page was opened (presence; a visit after a long gap triggers the catch-up)
POST /api/autopilot/{id}/{what}     undo | dismiss | accept (an idea)
POST /api/autopilot/mode            {"mode": "act" | "suggest"} (writes [autopilot] mode in config.toml)
"""
import re
import threading

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import autopilot
from ..config import ROOT

router = APIRouter()


@router.get("/api/autopilot")
def view(limit: int = 40):
    return autopilot.view(max(1, min(limit, 150)))


@router.post("/api/autopilot/think")
def think():
    if autopilot.STATUS.get("thinking"):
        return {"started": False, "thinking": True}
    threading.Thread(target=autopilot.think_now, daemon=True).start()
    return {"started": True}


@router.post("/api/autopilot/seen")
def seen():
    autopilot.seen()
    return {"ok": True}


class ModeIn(BaseModel):
    mode: str


@router.post("/api/autopilot/mode")
def set_mode(m: ModeIn):
    if m.mode not in ("act", "suggest"):
        raise HTTPException(400, "act or suggest")
    p = ROOT / "config.toml"
    t = p.read_text(encoding="utf-8")
    sec = re.search(r"^\[autopilot\][^\[]*", t, re.M)
    if not sec:
        raise HTTPException(400, "no [autopilot] section in config.toml")
    body = sec.group(0)
    nb = re.sub(r'^mode\s*=.*$', f'mode = "{m.mode}"', body, flags=re.M) if re.search(r"^mode\s*=", body, re.M) \
        else body.rstrip() + f'\nmode = "{m.mode}"\n'
    p.write_text(t.replace(body, nb), encoding="utf-8")
    return autopilot.settings()


@router.post("/api/autopilot/{fid}/{what}")
def resolve(fid: str, what: str):
    if not re.fullmatch(r"[a-z0-9]{4,24}", fid):
        raise HTTPException(400, "bad id")
    try:
        return autopilot.resolve(fid, what)
    except KeyError:
        raise HTTPException(404, "not found")
    except ValueError as e:
        raise HTTPException(400, str(e))
