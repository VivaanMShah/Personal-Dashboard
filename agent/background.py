"""Background work started with the server: the refresh loops and the alerts tick.

    full refresh      every [server] refresh_minutes (60)    all sources + brief
    tasks             every tasks_refresh_seconds (90)       Carmen, Notion, Google Calendar
    news              every news_refresh_seconds (60)        RSS headlines
    email             every email_refresh_seconds (120)      Gmail
    breaking          every breaking_refresh_seconds (120)   breaking-news poll
    alerts            every minute                           reminders, market moves, routines
    invest            every minute (each check on its own    your alerts, trade ideas, screens, risk, filings,
                      interval, see invest/loop.py)          earnings dates, scheduled Hermes jobs

Intervals are re-read from config.toml each round, so edits apply without a restart. They're a base: autopilot.pace()
halves one while things are happening in that area and triples it while you're away and it's quiet.
Every finished refresh pokes the autopilot (autopilot.py), which decides what the new data means and acts on it.
STATUS is shown on the page (snapshot["status"]): whether a refresh is running and the last error.
"""
import threading
import time

from . import refresh
from .config import load

STATUS = {"refreshing": False, "last_error": None, "google_auth": None}


def do_refresh(force_brief=False):
    """A full refresh, recording progress and errors in STATUS."""
    STATUS["refreshing"] = True
    try:
        refresh.run(force_brief=force_brief)
        STATUS["last_error"] = None
        _poke()
    except Exception as e:
        STATUS["last_error"] = str(e)
    finally:
        STATUS["refreshing"] = False


def refresh_in_background(force_brief=False):
    threading.Thread(target=do_refresh, kwargs={"force_brief": force_brief}, daemon=True).start()


def _poke():
    from . import autopilot
    autopilot.poke()


def _pace(area, base):
    from . import autopilot
    return autopilot.pace(area, base)


def _full_loop():
    while True:
        do_refresh()
        time.sleep(_pace("all", max(5, load()["server"].get("refresh_minutes", 60)) * 60))


def _every(key, default, floor, fn, name, first_wait=25):
    """Run fn every [server] <key> seconds (at least `floor`), after letting the first full refresh go first."""
    time.sleep(first_wait)
    while True:
        try:
            fn()
            _poke()
        except Exception as e:
            STATUS["last_error"] = f"{name}: {e}"[:300]
        time.sleep(max(floor, _pace(name, int(load()["server"].get(key, default)))))


def _alert_loop():
    from .alerts import routines
    while True:
        try:
            cfg = load()
            routines.tick(cfg, refresh.live_snapshot, llm=routines.make_llm(cfg), refresh_fn=do_refresh)
        except Exception as e:
            STATUS["alert_error"] = str(e)[:300]
        time.sleep(60)


def _history_loop():
    """Copy what's new into data/history.db every 15 min (headlines, email, alerts, notes, chats, portfolio value)."""
    from . import history
    time.sleep(90)
    while True:
        try:
            history.capture()
        except Exception as e:
            STATUS["history_error"] = str(e)[:300]
        time.sleep(15 * 60)


def _decisions_loop():
    """Decision inbox: collect what needs your call every 5 min, and expire old ones."""
    from . import decisions
    time.sleep(60)
    while True:
        try:
            decisions.collect()
            from . import focus
            focus.tick()
            from . import journal
            journal.check()
        except Exception as e:
            STATUS["decisions_error"] = str(e)[:300]
        time.sleep(5 * 60)


def start():
    """Start every loop as a daemon thread (called once when the server starts)."""
    from . import breaking

    def spawn(target, *args, **kw):
        threading.Thread(target=target, args=args, kwargs=kw, daemon=True).start()

    spawn(_full_loop)
    spawn(_every, "tasks_refresh_seconds", 90, 30, refresh.refresh_tasks, "tasks", first_wait=20)
    spawn(_alert_loop)
    spawn(_every, "news_refresh_seconds", 60, 30, refresh.refresh_news, "news")
    spawn(_every, "email_refresh_seconds", 120, 60, refresh.refresh_email, "email")
    spawn(_every, "breaking_refresh_seconds", 120, 60, breaking.poll, "breaking")
    from .invest import loop as invest_loop
    spawn(invest_loop.loop)  # your alerts, trade ideas, screens, risk, filings, earnings dates, Hermes jobs
    spawn(_history_loop)
    spawn(_decisions_loop)
    from . import autopilot
    spawn(autopilot.loop)
