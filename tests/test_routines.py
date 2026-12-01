"""Phase 4: alerts + routines (no network, no toasts: a fake sender records everything)."""
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.jarvis import routines  # noqa: E402

NOW = datetime(2026, 11, 25, 9, 35)  # a Wednesday
CFG = {"alerts": {"due_hours": 24, "move_pct": 3, "calendar_minutes": 15}, "routines": routines.DEFAULT_ROUTINES}


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(routines, "STATE", tmp_path / "alerts.json")


def iso(d):
    return d.isoformat()


def snap(**kw):
    base = {"tasks": [], "calendar": [], "watchlist": [], "market": [], "news_market": []}
    return {**base, **kw}


class Rec:
    def __init__(self):
        self.got = []

    def __call__(self, title, msg):
        self.got.append((title, msg))


def test_due_within_24h_only():
    s = snap(tasks=[{"source": "carmen", "title": "EWA 10", "due": iso(NOW + timedelta(hours=5))},
                    {"source": "carmen", "title": "Later", "due": iso(NOW + timedelta(hours=30))},
                    {"source": "carmen", "title": "Past", "due": iso(NOW - timedelta(hours=1))}])
    al = routines.find_alerts(s, NOW, CFG)
    assert [a["title"] for a in al] == ["Due in 5h: EWA 10"]
    assert "Nov 25 2026" in al[0]["message"]


def test_utc_due_converted_to_local():
    utc = (NOW + timedelta(hours=2)).astimezone().astimezone(__import__("datetime").timezone.utc)
    al = routines.find_alerts(snap(tasks=[{"source": "carmen", "title": "X", "due": utc.isoformat()}]), NOW, CFG)
    assert len(al) == 1


def test_watchlist_move_threshold():
    s = snap(watchlist=[{"symbol": "NVDA", "name": "NVDA", "price": 149.3, "change_pct": -3.91, "asof": "2026-11-25"},
                        {"symbol": "AAPL", "name": "AAPL", "price": 200, "change_pct": 1.2, "asof": "2026-11-25"}])
    al = routines.find_alerts(s, NOW, CFG)
    assert len(al) == 1 and al[0]["title"] == "NVDA -3.91%" and "as of 2026-11-25" in al[0]["message"]


def test_calendar_15_min():
    s = snap(calendar=[{"title": "Lab", "due": iso(NOW + timedelta(minutes=10)), "where": "Hitchcock"},
                       {"title": "Later", "due": iso(NOW + timedelta(minutes=40))}])
    al = routines.find_alerts(s, NOW, CFG)
    assert len(al) == 1 and al[0]["kind"] == "calendar" and "Hitchcock" in al[0]["message"]


def test_tick_dedupes_and_stamps_time():
    s = snap(watchlist=[{"symbol": "NVDA", "name": "NVDA", "price": 1, "change_pct": 5, "asof": "2026-11-25"}])
    cfg = {**CFG, "routines": []}
    r = Rec()
    routines.tick(cfg, lambda: s, now=NOW, sender=r)
    routines.tick(cfg, lambda: s, now=NOW + timedelta(minutes=1), sender=r)
    assert len(r.got) == 1
    assert "[Wed Nov 25 2026, 9:35 AM]" in r.got[0][1]


def test_mute_blocks_kind():
    routines.set_mute("market", True)
    s = snap(watchlist=[{"symbol": "NVDA", "name": "NVDA", "price": 1, "change_pct": 5, "asof": "x"}])
    r = Rec()
    routines.tick({**CFG, "routines": []}, lambda: s, now=NOW, sender=r)
    assert r.got == []
    routines.set_mute("market", False)  # unmuting doesn't replay the already-seen alert
    routines.tick({**CFG, "routines": []}, lambda: s, now=NOW, sender=r)
    assert r.got == []


def test_routine_fires_once_on_weekday():
    r = Rec()
    sent = routines.tick(CFG, lambda: snap(), now=NOW, sender=r)  # 9:35 -> market_open
    assert [x["kind"] for x in sent] == ["routine"] and r.got[0][0].startswith("Market open")
    routines.tick(CFG, lambda: snap(), now=NOW + timedelta(minutes=1), sender=r)
    assert len(r.got) == 1


def test_routine_skips_weekend_and_stale():
    r = Rec()
    sat = datetime(2026, 11, 28, 8, 0)
    routines.tick(CFG, lambda: snap(), now=sat, sender=r)
    routines.tick(CFG, lambda: snap(), now=NOW.replace(hour=11), sender=r)  # 9:35 was 85 min ago
    assert r.got == []


def test_morning_brief_template_has_dates():
    s = snap(tasks=[{"source": "carmen", "title": "EWA 10", "due": iso(NOW + timedelta(hours=6))}])
    title, body = routines.routine_text("brief", s, NOW.replace(hour=8))
    assert "Nov 25" in title and "EWA 10" in body and "2026" in body


def test_routine_uses_local_model_not_claude():
    class LLM:
        def __init__(self): self.seen = []
        def complete(self, msgs): self.seen.append(msgs); return {"content": "short recap"}
    llm = LLM()
    title, body = routines.routine_text("market", snap(market=[{"name": "S&P", "price": 1, "change_pct": 0.5, "asof": "2026-11-25"}]),
                                        NOW, llm)
    assert body == "short recap" and "as of 2026-11-25" in llm.seen[0][1]["content"]


def test_market_routine_refreshes_first():
    calls = []
    routines.tick(CFG, lambda: snap(), now=NOW, sender=Rec(), refresh_fn=lambda: calls.append(1))
    assert calls == [1]
