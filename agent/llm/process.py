"""Start/stop your local model server from the page.

The command comes from config.toml: [basalt] start_cmd (preferred), else [llamacpp] start_cmd.
The process is detached and its pid kept in data/llama.pid, so it survives a dashboard restart and can
still be stopped afterwards. Output goes to data/llama.log (the last line shows loading progress).
"""
import ctypes
import os
import subprocess
from pathlib import Path

import requests

from . import local
from ..config import ROOT

PID = ROOT / "data" / "llama.pid"  # file names predate Basalt; kept so a running model is still found
LOG = ROOT / "data" / "llama.log"
ENGINES = ("basalt", "llamacpp")


def _alive(pid: int) -> bool:
    # os.kill(pid, 0) would terminate the process on Windows, so ask the kernel instead
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def _pid():
    try:
        p = int(PID.read_text().strip().split(":")[-1])
        return p if _alive(p) else None
    except Exception:
        return None


def _tail(n=1):
    try:
        lines = [l.strip() for l in LOG.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
        return lines[-n:]
    except Exception:
        return []


def engine(cfg):
    """(section name, its config) of the engine the Start button runs, or (None, {})."""
    for name in ENGINES:
        sec = cfg.get(name, {})
        if (sec.get("start_cmd") or "").strip():
            return name, sec
    return None, {}


def _load_pct(cfg):
    """Basalt reports how far a model load is; llama.cpp doesn't."""
    url = cfg.get("basalt", {}).get("url")
    if not url:
        return None
    try:
        return requests.get(f"{url.rstrip('/')}/health", timeout=1).json().get("percent")
    except Exception:
        return None


def status(cfg):
    name, _ = engine(cfg)
    pid = _pid()
    found = local.find(cfg, fresh=True)
    if found:
        state = "ready"
    elif pid:
        state = "loading"
    elif PID.exists() and _tail():
        state = "crashed"
    else:
        state = "stopped"
    return {"state": state, "can_start": bool(name), "starts": name, "ours": bool(pid), "pid": pid,
            "engine": found and found["kind"], "model": found and found["label"],
            "percent": _load_pct(cfg) if state == "loading" else None,
            "log": _tail(1)[0][:200] if state in ("loading", "crashed") and _tail() else ""}


def _clean_env():
    """The dashboard runs inside its own .venv; a launched server (Basalt runs Python) must see your normal Python."""
    env = dict(os.environ)
    venv = env.pop("VIRTUAL_ENV", None)
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONUSERBASE", None)  # set by the Store Python the .venv is built on; hides your user packages
    root = str(ROOT).lower()
    parts = [x for x in env.get("PATH", "").split(os.pathsep)
             if x and not x.lower().startswith(root) and not (venv and x.lower().startswith(venv.lower()))]
    env["PATH"] = os.pathsep.join(parts)
    return env


def start(cfg):
    name, sec = engine(cfg)
    if not name:
        raise ValueError("Set start_cmd under [basalt] or [llamacpp] in config.toml first")
    if _pid() or local.find(cfg, fresh=True):
        return status(cfg)
    cmd = sec["start_cmd"].strip()
    exe = cmd.split('"')[1] if cmd.startswith('"') else cmd.split()[0]
    cwd = sec.get("start_cwd") or (str(Path(exe).parent) if Path(exe).parent.exists() else None)
    log = open(LOG, "w", encoding="utf-8")
    flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:  # break out of the scheduler's job so restarting the dashboard doesn't kill the model
        p = subprocess.Popen(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             env=_clean_env(), creationflags=flags | 0x01000000)  # CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        p = subprocess.Popen(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             env=_clean_env(), creationflags=flags)
    PID.write_text(f"{name}:{p.pid}")
    local._cache["at"] = 0
    return {**status(cfg), "state": "loading"}


def stop(cfg):
    pid = _pid()
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    PID.unlink(missing_ok=True)
    local._cache["at"] = 0
    return status(cfg)
