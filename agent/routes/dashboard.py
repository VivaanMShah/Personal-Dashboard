"""The Today page's data: snapshot, refresh, email sender rules, breaking news, and page prefs."""
import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import background, refresh
from ..config import DATA

router = APIRouter()
UI_FILE = DATA / "ui.json"


@router.get("/api/snapshot")
def snapshot():
    """Everything the page shows, with your own tasks merged in live and the refresh status."""
    snap = refresh.live_snapshot()
    snap["status"] = background.STATUS
    return snap


class RefreshReq(BaseModel):
    brief: bool = False


@router.post("/api/refresh")
def do_refresh(req: RefreshReq | None = None):
    if background.STATUS["refreshing"]:
        return {"ok": True, "already_running": True}
    background.refresh_in_background(force_brief=bool(req and req.brief))
    return {"ok": True}


class EmailRuleIn(BaseModel):
    who: str
    kind: str  # always | never | clear


@router.post("/api/email/rule")
def email_rule(body: EmailRuleIn):
    """Always show / never show mail from a sender (data/email_rules.json)."""
    from .. import email_filter
    if body.kind not in ("always", "never", "clear"):
        raise HTTPException(400, "kind must be always, never or clear")
    try:
        return email_filter.save_rule(body.who, body.kind)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/breaking")
def breaking_get():
    """Breaking news: posts the local model rated, with Google News confirmation."""
    from .. import breaking
    return breaking.get()


@router.get("/api/ui")
def ui_get():
    """Page layout/theme prefs, shared by every device that opens the dashboard."""
    try:
        return json.loads(UI_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


@router.post("/api/ui")
def ui_set(body: dict):
    raw = json.dumps(body)
    if len(raw) > 20000:
        raise HTTPException(400, "too big")
    UI_FILE.write_text(raw, encoding="utf-8")
    return {"ok": True}
