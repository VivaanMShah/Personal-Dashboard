"""Focus sessions that actually do something to the PC (started from the Now card).

start(title, minutes, opts) can, each one switchable per session:
    silence     turn off Windows toast notifications (restored after)
    hold        hold dashboard / Discord alerts (deadlines and meetings still come through); the held ones are sent when focus ends
    minimize    minimize every window (Win+D style); they come back when focus ends
    close       close apps from [focus] close_apps in config.toml, e.g. ["steam", "EpicGamesLauncher"] (empty by default;
                they are not reopened)
    open        open a link or file for the task (the task's link, if it has one)
stop() undoes it, logs the session to history and shows a "Focus done" toast. A timer stops it at the end; tick() (background
loop) is the backstop if the server restarted mid-session. State: data/focus_state.json.
"""

import json
import os
import subprocess
import threading
from datetime import datetime, timedelta

from .config import DATA

FILE = DATA / "focus_state.json"
URGENT = {"due", "calendar"}  # still delivered during focus
DEFAULT_OPTS = {"silence": True, "hold": True, "minimize": True, "close": False, "open": ""}
_lock = threading.RLock()
_timer = {"t": None}
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_REG = r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings"
_VAL = "NOC_GLOBAL_SETTING_TOASTS_ENABLED"


def state() -> dict | None:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save(s):
    if s is None:
        FILE.unlink(missing_ok=True)
    else:
        FILE.write_text(json.dumps(s, indent=1), encoding="utf-8")


def active(now: datetime | None = None) -> bool:
    s = state()
    return bool(s) and s["ends"] > (now or datetime.now()).isoformat()


# ---------------- PC actions (Windows; no-ops elsewhere) ----------------
def _toasts(enable: bool | None):
    """Set Windows toasts on/off; returns the previous value (1/0/None)."""
    if os.name != "nt":
        return None
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _REG) as k:
        try:
            prev = winreg.QueryValueEx(k, _VAL)[0]
        except FileNotFoundError:
            prev = None
        if enable is None:
            winreg.DeleteValue(k, _VAL) if prev is not None else None
        else:
            winreg.SetValueEx(k, _VAL, 0, winreg.REG_DWORD, 1 if enable else 0)
    return prev


def _ps(script: str):
    if os.name == "nt":
        subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            creationflags=NOWIN,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _minimize(on: bool):
    _ps("(New-Object -ComObject Shell.Application)." + ("MinimizeAll()" if on else "UndoMinimizeALL()"))


def _close(apps: list[str]) -> list[str]:
    closed = []
    for a in apps:
        name = os.path.basename(str(a)).removesuffix(".exe")
        if not name or name.lower() in {
            "python",
            "pythonw",
            "node",
            "explorer",
            "hermes",
            "powershell",
            "cmd",
            "code",
            "claude",
        }:
            continue  # never the dashboard itself, the shell or the editor
        if os.name == "nt":
            r = subprocess.run(["taskkill", "/IM", f"{name}.exe"], capture_output=True, creationflags=NOWIN)
            if r.returncode == 0:
                closed.append(name)
    return closed


def _open(target: str):
    if target and os.name == "nt" and (target.startswith(("http://", "https://")) or os.path.exists(target)):
        os.startfile(target)  # noqa: S606 (a link or file he picked for the task)


# ---------------- start / stop ----------------
def start(
    title: str, minutes: float, opts: dict | None = None, cfg: dict | None = None, now: datetime | None = None
) -> dict:
    from .config import load

    cfg, now = cfg or load(), now or datetime.now()
    if not 1 <= minutes <= 240:
        raise ValueError("focus is 1-240 minutes")
    o = {**DEFAULT_OPTS, **{k: v for k, v in (opts or {}).items() if k in DEFAULT_OPTS}}
    with _lock:
        if active(now):
            stop(completed=False, log=True)
        s = {
            "title": (title or "Focus")[:200],
            "started": now.isoformat(timespec="seconds"),
            "ends": (now + timedelta(minutes=minutes)).isoformat(timespec="seconds"),
            "minutes": minutes,
            "opts": o,
            "did": [],
            "held": [],
        }
        if o["silence"]:
            try:
                s["prev_toasts"] = _toasts(False)
                s["did"].append("Windows notifications silenced")
            except Exception as e:
                s["did"].append(f"couldn't silence notifications: {e}"[:80])
        if o["minimize"]:
            _minimize(True)
            s["did"].append("windows minimized")
        if o["close"]:
            closed = _close(cfg.get("focus", {}).get("close_apps") or [])
            s["did"].append(f"closed {', '.join(closed)}" if closed else "no listed apps were open")
        if o["hold"]:
            s["did"].append("alerts held until you're done")
        if o["open"]:
            _open(o["open"])
            s["did"].append("opened the task link")
        _save(s)
        _arm(minutes * 60)
    return s


def _arm(seconds):
    if _timer["t"]:
        _timer["t"].cancel()
    t = threading.Timer(max(1, seconds), lambda: stop(completed=True))
    t.daemon = True
    t.start()
    _timer["t"] = t


def stop(completed: bool = True, log: bool = True, now: datetime | None = None) -> dict | None:
    """Undo everything, send held alerts, log it. Returns the finished session (None if none was running)."""
    from . import alerts

    now = now or datetime.now()
    with _lock:
        s = state()
        if not s:
            return None
        _save(None)
        if _timer["t"]:
            _timer["t"].cancel()
            _timer["t"] = None
    o = s.get("opts", {})
    if o.get("silence"):
        try:
            _toasts(None if s.get("prev_toasts") is None else bool(s["prev_toasts"]))
        except Exception:
            pass
    if o.get("minimize"):
        _minimize(False)
    started = datetime.fromisoformat(s["started"])
    mins = round(min(s["minutes"], (now - started).total_seconds() / 60), 1)
    if log and mins >= 1:
        from . import history

        history.add(
            "focus",
            s["started"],
            s["title"],
            f"{round(mins)} min{'' if completed else ' (stopped early)'}",
            ts=s["started"],
            meta={"minutes": mins, "done": completed},
        )
    try:
        alerts.toast(
            "Focus done" if completed else "Focus stopped",
            f"{s['title']} · {round(mins)} min" + (f" · {len(s['held'])} alerts were held" if s.get("held") else ""),
        )
    except Exception:
        pass
    for a in s.get("held", []):  # deliver what was held, oldest first
        try:
            alerts.send(a, routines_cfg(), now)
        except Exception:
            pass
    return {**s, "done_minutes": mins}


def routines_cfg():
    from .config import load

    return load()


def hold(alert: dict, now: datetime | None = None) -> bool:
    """Called by routines.push: keep a non-urgent alert for later while focusing. True if held."""
    if alert.get("kind") in URGENT:
        return False
    with _lock:
        s = state()
        if not s or not s.get("opts", {}).get("hold") or s["ends"] <= (now or datetime.now()).isoformat():
            return False
        s["held"] = (s.get("held", []) + [alert])[-30:]
        _save(s)
    return True


def tick(now: datetime | None = None):
    """Backstop: end an expired session (e.g. the server restarted mid-focus) or re-arm the timer."""
    now = now or datetime.now()
    s = state()
    if not s:
        return
    if s["ends"] <= now.isoformat():
        stop(completed=True, now=now)
    elif not _timer["t"]:
        _arm((datetime.fromisoformat(s["ends"]) - now).total_seconds())
