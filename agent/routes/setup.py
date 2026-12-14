"""The Settings page: change config.toml (fields in agent/settings.py), test a connection, sign in to Google."""
import json
import threading

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from .. import background, settings
from ..config import DATA, SECRETS, load, resolve, set_value

router = APIRouter()


def own_page(x_dash: str | None = Header(None), sec_fetch_site: str | None = Header(None)):
    """Only this dashboard's own pages (or a script sending X-Dash) may change settings, not another website you have open."""
    if x_dash != "1" and sec_fetch_site != "same-origin":
        raise HTTPException(403, "Open this from the dashboard")


class SettingIn(BaseModel):
    section: str
    key: str
    value: str | bool | int | float | list[str]


class ChangesIn(BaseModel):
    changes: list[SettingIn]


@router.get("/api/settings")
def get_settings():
    """Every field on the Settings page. Secrets come back as set / not set, never the value."""
    return {"groups": settings.view(load())}


@router.post("/api/settings", dependencies=[Depends(own_page)])
def save_settings(body: ChangesIn | SettingIn):
    """{changes: [{section, key, value}]}, or a single one (the classic page)."""
    try:
        settings.save([c.model_dump() for c in (body.changes if isinstance(body, ChangesIn) else [body])])
    except ValueError as e:
        raise HTTPException(400, str(e))
    background.refresh_in_background()
    return {"ok": True, "groups": settings.view(load())}


@router.post("/api/settings/test/{what}", dependencies=[Depends(own_page)])
def test_connection(what: str):
    try:
        return settings.test(what, load())
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/setup")
def setup():
    """Which sources are connected (booleans only, never the values)."""
    from ..sources.google_src import EXPIRED, TOKEN
    cfg = load()
    try:
        errors = json.loads((DATA / "snapshot.json").read_text(encoding="utf-8")).get("errors") or {}
    except (OSError, ValueError):
        errors = {}
    return {
        "google": TOKEN.exists(),
        "google_expired": EXPIRED in str(errors.get("calendar", "")),
        "google_creds": resolve(cfg["google"]["credentials_file"]).exists(),
        "carmen": bool(cfg["carmen"].get("ics_url") or cfg["carmen"].get("api_token")),
        "notion": bool(cfg["notion"].get("token") and cfg["notion"].get("database_id")),
        "google_auth": background.STATUS["google_auth"],
    }


@router.post("/api/connect/google/credentials", dependencies=[Depends(own_page)])
def google_credentials(body: dict):
    if "installed" not in body and "web" not in body:
        raise HTTPException(400, "That isn't a Google OAuth client file")
    (SECRETS / "google_credentials.json").write_text(json.dumps(body))
    set_value("google", "credentials_file", "secrets/google_credentials.json")
    return {"ok": True}


@router.post("/api/connect/google", dependencies=[Depends(own_page)])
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
