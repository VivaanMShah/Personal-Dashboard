"""Turn the agent on and off: the local model (Basalt) and the Hermes bots (the gateway behind Discord).

The dashboard server stays up either way (its watchdog restarts it), so this works from any of your devices on
Tailscale even while the bots are off. Used by routes/power.py, the header's power button and `dash agent`.
The gateway serves every Hermes profile, so "bot" switches the regular and the admin bot together.
"""

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from . import llm
from .config import load
from .hermes import acp

# ---- Turn the agent on and off: the local model (Basalt) and the Hermes bots (the gateway behind Discord).
WHAT = ("model", "bot", "all")
_lock = threading.Lock()


def _hermes_home() -> Path:
    return Path(os.path.expandvars(r"%LOCALAPPDATA%\hermes"))


def bot_status() -> dict:
    """Read from the files the gateway keeps, because `hermes gateway status` takes seconds."""
    try:
        s = json.loads((_hermes_home() / "gateway_state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "off", "bots": []}
    if not s.get("pid") or not llm._alive(int(s["pid"])):
        return {"state": "off", "bots": []}
    bots = [{"name": k, "state": (v or {}).get("state")} for k, v in (s.get("platforms") or {}).items()]
    state = "on" if s.get("gateway_state") == "running" else "starting"
    return {"state": state, "bots": bots, "busy": s.get("active_agents") or 0}


def status(cfg) -> dict:
    m = llm.status(cfg)
    return {
        "model": {
            "state": {"ready": "on", "loading": "starting", "crashed": "crashed"}.get(m["state"], "off"),
            "name": m["model"],
            "percent": m["percent"],
            "can_start": m["can_start"],
            "log": m["log"],
        },
        "bot": bot_status(),
    }


def _stop_model(cfg):
    llm.stop(cfg)
    if not llm.find(cfg, fresh=True):
        return
    # Started outside the dashboard (a terminal): find it by its port, and only kill it if it really is Basalt.
    u = urlparse(cfg.get("basalt", {}).get("url") or "")
    if u.hostname not in ("127.0.0.1", "localhost") or not u.port:
        raise RuntimeError("The model isn't running on this PC, so it can't be stopped from here")
    ps = (
        f"$c = Get-NetTCPConnection -LocalPort {u.port} -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1;"
        'if ($c) { $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)";'
        "if ($p.CommandLine -match 'basalt') { $p.ProcessId } }"
    )
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout.strip()
    if not out.isdigit():
        raise RuntimeError("Something is using the model's port, but it isn't Basalt. Left it alone.")
    subprocess.run(
        ["taskkill", "/PID", out, "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW
    )
    llm._cache["at"] = 0


def switch(cfg, what: str, on: bool, force: bool = False) -> dict:
    """Returns the new status plus `errors` {what: message}. One part failing doesn't stop the other."""
    if what not in WHAT:
        raise ValueError(f"what must be one of {', '.join(WHAT)}")
    errors = {}
    with _lock:
        if what in ("model", "all"):
            try:
                llm.start(cfg) if on else _stop_model(cfg)
            except Exception as e:
                errors["model"] = str(e)[:300]
        if what in ("bot", "all"):
            try:
                if (bot_status()["state"] == "off") == on:  # already where he wants it: do nothing
                    # Without -y Hermes refuses to stop while a chat or job is running; `force` interrupts it.
                    args = ("start",) if on else ("stop", *(("-y",) if force else ()))
                    acp.hermes_cli(cfg, "gateway", *args, timeout=120)
                    for _ in range(20 if on else 0):  # the task returns before the gateway has written its state
                        if bot_status()["state"] != "off":
                            break
                        time.sleep(1)
                    else:
                        if on:
                            errors["bot"] = "Hermes was told to start but isn't up yet. Check again in a minute."
            except Exception as e:
                errors["bot"] = str(e)[:300]
    return {**status(cfg), "errors": errors}


# ---- Agent on/off from any of your devices.
router = APIRouter()


class PowerIn(BaseModel):
    what: Literal["model", "bot", "all"] = "all"
    on: bool
    force: bool = False


@router.get("/api/power")
def get_power():
    return status(load())


@router.post("/api/power")
def set_power(body: PowerIn, x_dash: str | None = Header(None)):
    if x_dash != "1":
        raise HTTPException(403, "Missing X-Dash header")
    return switch(load(), body.what, body.on, body.force)
