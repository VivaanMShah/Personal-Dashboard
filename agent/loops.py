"""Everything that runs in the background while the server is up.

Each loop is a daemon thread started once by `start()`: the full refresh, quicker refreshes for tasks, news,
email and breaking news, the once-a-minute alerts tick, the research desk, history capture, the decision
inbox, and the autopilot. A loop that fails records the error in STATUS and tries again next round.
"""

import threading
import time


def load():
    from .config import load

    return load()


STATUS = {"refreshing": False, "last_error": None, "google_auth": None}


def do_refresh(force_brief=False):
    """Run a full refresh now, keeping STATUS up to date."""
    from . import refresh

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
    """Tell the autopilot something changed."""
    from . import autopilot

    autopilot.poke()


def _pace(area, seconds):
    """The autopilot stretches or shrinks refresh intervals depending on what's going on."""
    from . import autopilot

    return autopilot.pace(area, seconds)


def _full_loop():
    while True:
        do_refresh()
        minutes = max(5, load()["server"].get("refresh_minutes", 60))
        time.sleep(_pace("all", minutes * 60))


def _every(key, default, floor, fn, name, first_wait=25):
    """Run fn every [server] <key> seconds (at least `floor`), after giving the first full refresh a head start."""
    time.sleep(first_wait)
    while True:
        try:
            fn()
            _poke()
        except Exception as e:
            STATUS["last_error"] = f"{name}: {e}"[:300]
        time.sleep(max(floor, _pace(name, int(load()["server"].get(key, default)))))


def _repeat(fn, minutes, first_wait, error_key):
    """Run fn every few minutes forever."""
    time.sleep(first_wait)
    while True:
        try:
            fn()
        except Exception as e:
            STATUS[error_key] = str(e)[:300]
        time.sleep(minutes * 60)


def _alerts_tick():
    from . import alerts, refresh

    cfg = load()
    alerts.tick(cfg, refresh.live_snapshot, llm=alerts.make_llm(cfg), refresh_fn=do_refresh)


def _inbox_tick():
    """Collect what needs your call, end finished focus sessions, check the journal."""
    from . import decisions, focus, journal

    decisions.collect()
    focus.tick()
    journal.check()


def start():
    from . import autopilot, breaking, history, refresh, robinhood
    from .invest import loop as invest_loop

    def spawn(target, *args, **kw):
        threading.Thread(target=target, args=args, kwargs=kw, daemon=True).start()

    spawn(_full_loop)
    spawn(_every, "tasks_refresh_seconds", 90, 30, refresh.refresh_tasks, "tasks", first_wait=20)
    spawn(_every, "news_refresh_seconds", 60, 30, refresh.refresh_news, "news")
    spawn(_every, "email_refresh_seconds", 120, 60, refresh.refresh_email, "email")
    spawn(_every, "breaking_refresh_seconds", 120, 60, breaking.poll, "breaking")
    spawn(_repeat, _alerts_tick, 1, 0, "alert_error")
    spawn(_repeat, history.capture, 15, 90, "history_error")  # copy what's new into data/history.db
    spawn(_repeat, _inbox_tick, 5, 60, "decisions_error")
    spawn(_repeat, robinhood.tick, 30, 40, "robinhood_error")  # positions and cash, once you connect it
    spawn(invest_loop.loop)  # your alerts, trade ideas, screens, risk, filings, earnings dates, Hermes jobs
    spawn(autopilot.loop)
