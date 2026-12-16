"""The invest background loop (started by background.py): one thread, a check every minute.

    every minute     alerts you set (reminders, price levels), earnings/FOMC alerts, scheduled Hermes jobs
    every 5 min      trade ideas: entries, stops, targets, review dates
    every 15 min     screens (weekdays 9:00-17:00, plus once after the close and once at start)
    every 30 min     portfolio risk checks
    every 60 min     SEC filings
    twice a day      earnings / dividend / FOMC dates
    once a day       your signal-lab rules, after the close (weekdays from 17:00)
Set [invest] enabled = false in config.toml to turn it all off. STATUS (last run, last error) is on /api/invest/status.
"""

import time
from datetime import datetime

from ..config import load

STATUS: dict[str, dict] = {}
EVERY = {
    "custom": 60,
    "events_alerts": 60,
    "jobs": 60,
    "ideas": 300,
    "screens": 900,
    "risk": 1800,
    "filings": 3600,
    "events": 3600,
    "signals": 3600,
}


def _due(name: str, now: float) -> bool:
    last = STATUS.get(name, {}).get("at_ts", 0)
    return now - last >= EVERY[name]


def _run(name: str, fn):
    t = time.time()
    try:
        fn()
        STATUS[name] = {"at": datetime.now().isoformat(timespec="seconds"), "at_ts": t, "error": None}
    except Exception as e:
        STATUS[name] = {
            "at": datetime.now().isoformat(timespec="seconds"),
            "at_ts": t,
            "error": f"{type(e).__name__}: {e}"[:300],
        }


def _market_hours(now: datetime) -> bool:
    return now.weekday() < 5 and 9 <= now.hour < 17


def round_once(now_ts: float | None = None):
    """One pass: run whatever is due."""
    from .. import alerts
    from ..hermes import jobs
    from . import ideas, market, signals

    cfg = load()
    if not cfg.get("invest", {}).get("enabled", True):
        return
    now_ts = now_ts or time.time()
    now = datetime.fromtimestamp(now_ts)
    plan = [
        ("custom", lambda: alerts.check(now, cfg=cfg)),
        ("events", lambda: market.refresh_events(now=now)),
        ("events_alerts", lambda: market.alerts(now, cfg)),
        ("jobs", lambda: jobs.schedule(now, cfg)),
        ("ideas", lambda: ideas.check(now, cfg=cfg)),
        ("risk", lambda: ideas.refresh(now, cfg)),
        ("filings", lambda: market.refresh_filings(cfg, now)),
    ]
    first_screen = "screens" not in STATUS
    if first_screen or _market_hours(now) or (now.weekday() < 5 and now.hour == 17 and _due("screens", now_ts)):
        plan.append(("screens", lambda: market.refresh_screens(now, cfg=cfg)))
    if (
        now.weekday() < 5
        and now.hour >= 17
        and signals.rules()
        and str(signals._load().get("last_run", ""))[:10] != now.strftime("%Y-%m-%d")
    ):
        plan.append(("signals", lambda: signals.run_live(now)))
    for name, fn in plan:
        if _due(name, now_ts):
            _run(name, fn)


def loop(first_wait: int = 60):
    time.sleep(first_wait)  # let the first full refresh and breaking poll go first
    while True:
        try:
            round_once()
        except Exception as e:
            STATUS["loop"] = {"at": datetime.now().isoformat(timespec="seconds"), "error": str(e)[:300]}
        time.sleep(60)
