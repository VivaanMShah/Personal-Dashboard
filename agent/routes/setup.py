"""Connect sources from the page: Carmen and Notion settings, Google sign-in."""
import json
import threading

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import background
from ..config import SECRETS, load, resolve, set_value

router = APIRouter()

# the only config.toml values the page may change
SETTABLE = {
    ("carmen", "ics_url"), ("carmen", "api_token"),
    ("notion", "token"), ("notion", "database_id"),
}


class SettingIn(BaseModel):
    section: str
    key: str
    value: str


@router.post("/api/settings")
def settings(s: SettingIn):
    if (s.section, s.key) not in SETTABLE:
        raise HTTPException(400, "not editable here")
    set_value(s.section, s.key, s.value.strip())
    background.refresh_in_background()
    return {"ok": True}


@router.get("/api/setup")
def setup():
    """Which sources are connected (booleans only, never the values)."""
    from ..sources.google_src import TOKEN
    cfg = load()
    return {
        "google": TOKEN.exists(),
        "google_creds": resolve(cfg["google"]["credentials_file"]).exists(),
        "carmen": bool(cfg["carmen"].get("ics_url") or cfg["carmen"].get("api_token")),
        "notion": bool(cfg["notion"].get("token") and cfg["notion"].get("database_id")),
        "google_auth": background.STATUS["google_auth"],
    }


@router.post("/api/connect/google/credentials")
def google_credentials(body: dict):
    if "installed" not in body and "web" not in body:
        raise HTTPException(400, "That isn't a Google OAuth client file")
    (SECRETS / "google_credentials.json").write_text(json.dumps(body))
    set_value("google", "credentials_file", "secrets/google_credentials.json")
    return {"ok": True}


@router.post("/api/connect/google")
def google_connect():
    """Opens Google's sign-in in your browser; finishes in the background."""
    from ..sources import google_src

    def run():
        background.STATUS["google_auth"] = "waiting"
        try:
            google_src.get_creds(load(), interactive=True)
            background.STATUS["google_auth"] = "ok"
            background.do_refresh()
        except Exception as e:
            background.STATUS["google_auth"] = f"error: {e}"[:200]
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True}
