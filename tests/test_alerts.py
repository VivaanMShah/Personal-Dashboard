"""Alerts: reminders, market moves, routines and the signed one-click links."""

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from agent import alerts, tasks

# Signed one-click links


@pytest.fixture(autouse=True)
def key(tmp_path, monkeypatch):
    monkeypatch.setattr(alerts, "KEY_FILE", tmp_path / "link_key")


T = {"source": "carmen", "key": "carmen|HW 5|2026-12-04T15:00", "id": None, "title": "HW 5"}


def test_roundtrip_and_tamper():
    tok = alerts.make(T)
    assert alerts.read(tok) == {"source": "carmen", "key": T["key"], "id": None, "title": "HW 5"}
    raw, sig = tok.split(".")
    assert alerts.read(raw[:-2] + "AA." + sig) is None  # payload changed
    assert alerts.read(raw + ".AAAAAAAAAAAAAAAAAAAAAA") is None  # wrong signature
    assert alerts.read("junk") is None and alerts.read("") is None


def test_expired(monkeypatch):
    tok = alerts.make(T, days=-1)
    assert alerts.read(tok) is None


def test_link_endpoint_dismisses_and_undoes(monkeypatch):
    calls = []
    monkeypatch.setattr(tasks, "dismiss", lambda k, title="": calls.append(("dismiss", k)))
    monkeypatch.setattr(tasks, "undismiss", lambda k: calls.append(("undo", k)))
    tok = alerts.make(T)
    r = tasks.link_done(tok)
    body = r.body.decode()
    assert r.status_code == 200 and "Marked submitted" in body and "HW 5" in body and "/a/undo?t=" in body
    assert tasks.link_undo(tok).status_code == 200
    assert calls == [("dismiss", T["key"]), ("undo", T["key"])]
    assert tasks.link_done("forged.sig").status_code == 400 and len(calls) == 2


def test_reminder_toast_gets_done_button():
    now = alerts.datetime(2026, 12, 3, 12, 0)
    t = {**T, "due": (now + alerts.timedelta(hours=2)).isoformat(), "url": "https://osu.instructure.com/x"}
    al = alerts.due_reminder(t, now, {"alerts": {"due_reminders": [24, 3]}})
    b = alerts.done_button(al, 8787)
    assert b["done_label"] == "Mark submitted" and b["done"].startswith("http://127.0.0.1:8787/a/done?t=")
    assert alerts.read(b["done"].split("t=", 1)[1])["key"] == T["key"]
    x = alerts.toast_xml(al["title"], al["message"], "http://127.0.0.1:8787/", al["url"], **b)
    assert x.index("Mark submitted") < x.index("Open task") and "Open dashboard" not in x
    assert alerts.done_button({"kind": "market"}, 8787) == {}


# Reminders, moves and routines

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


NOW = datetime(2026, 11, 25, 9, 35)  # a Wednesday
CFG = {"alerts": {"due_hours": 24, "move_pct": 3, "calendar_minutes": 15}, "routines": alerts.DEFAULT_ROUTINES}


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(alerts, "STATE", tmp_path / "alerts.json")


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
    s = snap(
        tasks=[
            {"source": "carmen", "title": "EWA 10", "due": iso(NOW + timedelta(hours=5))},
            {"source": "carmen", "title": "Later", "due": iso(NOW + timedelta(hours=30))},
            {"source": "carmen", "title": "Past", "due": iso(NOW - timedelta(hours=1))},
        ]
    )
    al = alerts.find_alerts(s, NOW, CFG)
    assert [a["title"] for a in al] == ["Due in 5h: EWA 10"]
    assert "Nov 25 2026" in al[0]["message"]


def test_utc_due_converted_to_local():
    utc = (NOW + timedelta(hours=2)).astimezone().astimezone(__import__("datetime").timezone.utc)
    al = alerts.find_alerts(snap(tasks=[{"source": "carmen", "title": "X", "due": utc.isoformat()}]), NOW, CFG)
    assert len(al) == 1


def test_watchlist_move_threshold():
    s = snap(
        watchlist=[
            {"symbol": "NVDA", "name": "NVDA", "price": 149.3, "change_pct": -3.91, "asof": "2026-11-25"},
            {"symbol": "AAPL", "name": "AAPL", "price": 200, "change_pct": 1.2, "asof": "2026-11-25"},
        ]
    )
    al = alerts.find_alerts(s, NOW, CFG)
    assert len(al) == 1 and al[0]["title"] == "NVDA -3.91%" and "as of 2026-11-25" in al[0]["message"]


def test_calendar_15_min():
    s = snap(
        calendar=[
            {"title": "Lab", "due": iso(NOW + timedelta(minutes=10)), "where": "Hitchcock"},
            {"title": "Later", "due": iso(NOW + timedelta(minutes=40))},
        ]
    )
    al = alerts.find_alerts(s, NOW, CFG)
    assert len(al) == 1 and al[0]["kind"] == "calendar" and "Hitchcock" in al[0]["message"]


def test_tick_dedupes_and_stamps_time():
    s = snap(watchlist=[{"symbol": "NVDA", "name": "NVDA", "price": 1, "change_pct": 5, "asof": "2026-11-25"}])
    cfg = {**CFG, "routines": []}
    r = Rec()
    alerts.tick(cfg, lambda: s, now=NOW, sender=r)
    alerts.tick(cfg, lambda: s, now=NOW + timedelta(minutes=1), sender=r)
    assert len(r.got) == 1
    assert "[Wed Nov 25 2026, 9:35 AM]" in r.got[0][1]


def test_mute_blocks_kind():
    alerts.set_mute("market", True)
    s = snap(watchlist=[{"symbol": "NVDA", "name": "NVDA", "price": 1, "change_pct": 5, "asof": "x"}])
    r = Rec()
    alerts.tick({**CFG, "routines": []}, lambda: s, now=NOW, sender=r)
    assert r.got == []
    alerts.set_mute("market", False)  # unmuting doesn't replay the already-seen alert
    alerts.tick({**CFG, "routines": []}, lambda: s, now=NOW, sender=r)
    assert r.got == []


def test_routine_fires_once_on_weekday():
    r = Rec()
    sent = alerts.tick(CFG, lambda: snap(), now=NOW, sender=r)  # 9:35 -> market_open
    assert [x["kind"] for x in sent] == ["routine"] and r.got[0][0].startswith("Market open")
    alerts.tick(CFG, lambda: snap(), now=NOW + timedelta(minutes=1), sender=r)
    assert len(r.got) == 1


def test_routine_skips_weekend_and_stale():
    r = Rec()
    sat = datetime(2026, 11, 28, 8, 0)
    alerts.tick(CFG, lambda: snap(), now=sat, sender=r)
    alerts.tick(CFG, lambda: snap(), now=NOW.replace(hour=11), sender=r)  # 9:35 was 85 min ago
    assert r.got == []


def test_morning_brief_template_has_dates():
    s = snap(tasks=[{"source": "carmen", "title": "EWA 10", "due": iso(NOW + timedelta(hours=6))}])
    title, body = alerts.routine_text("brief", s, NOW.replace(hour=8))
    assert "Nov 25" in title and "EWA 10" in body and "2026" in body


def test_routine_uses_local_model_not_claude():
    class LLM:
        def __init__(self):
            self.seen = []

        def complete(self, msgs):
            self.seen.append(msgs)
            return {"content": "short recap"}

    llm = LLM()
    title, body = alerts.routine_text(
        "market", snap(market=[{"name": "S&P", "price": 1, "change_pct": 0.5, "asof": "2026-11-25"}]), NOW, llm
    )
    assert body == "short recap" and "as of 2026-11-25" in llm.seen[0][1]["content"]


def test_market_routine_refreshes_first():
    calls = []
    alerts.tick(CFG, lambda: snap(), now=NOW, sender=Rec(), refresh_fn=lambda: calls.append(1))
    assert calls == [1]


# ---- deadline reminders: 24h + 3h stages, exams, quiet hours ----
RCFG = {
    "alerts": {"due_reminders": [24, 3], "exam_reminder_hours": 48, "quiet_hours": "23:30-07:30"},
    "routines": [],
    "server": {"port": 8787},
}


def test_reminder_stages_fire_once_each():
    t = {"source": "carmen", "title": "Lab", "due": iso(NOW + timedelta(hours=26))}
    r = Rec()
    for hours_left in (26, 23, 20, 2.5, 2):  # nothing, 24h, (dedup), 3h, (dedup)
        now = NOW + timedelta(hours=26 - hours_left)
        alerts.tick(RCFG, lambda: snap(tasks=[t]), now=now, sender=r)
    assert [x[0] for x in r.got] == ["Due in 23h: Lab", "Due in 2h: Lab"]


def test_late_task_gets_only_closest_stage():
    t = {"source": "notion", "title": "Quick", "due": iso(NOW + timedelta(hours=2))}
    al = alerts.find_alerts(snap(tasks=[t]), NOW, RCFG)
    assert len(al) == 1 and al[0]["stage"] == 3


def test_exam_heads_up_two_days_out():
    t = {"source": "carmen", "title": "Midterm", "kind": "exam", "due": iso(NOW + timedelta(hours=40))}
    al = alerts.find_alerts(snap(tasks=[t]), NOW, RCFG)
    assert al[0]["title"].startswith("Exam in") and "reviewing" in al[0]["message"]


def test_quiet_hours_hold_then_send():
    night = datetime(2026, 11, 25, 23, 45)
    t = {"source": "carmen", "title": "Early", "due": iso(night + timedelta(hours=10))}
    r = Rec()
    alerts.tick(RCFG, lambda: snap(tasks=[t]), now=night, sender=r)
    assert r.got == []
    alerts.tick(RCFG, lambda: snap(tasks=[t]), now=datetime(2026, 11, 26, 7, 31), sender=r)
    assert len(r.got) == 1


def test_quiet_window_math():
    assert alerts.quiet_now(RCFG, datetime(2026, 1, 1, 2, 0))
    assert not alerts.quiet_now(RCFG, datetime(2026, 1, 1, 12, 0))
    assert not alerts.quiet_now({"alerts": {"quiet_hours": ""}}, datetime(2026, 1, 1, 2, 0))


def test_upcoming_reminders_and_legacy_config():
    t = {"source": "carmen", "title": "HW", "due": iso(NOW + timedelta(hours=30))}
    up = alerts.upcoming_reminders(snap(tasks=[t]), NOW, RCFG, alerts.load_state())
    assert [u["stage"] for u in up] == [24, 3]
    assert alerts.reminder_stages({"alerts": {"due_hours": 12}}) == [12]


def test_toast_xml_escapes_and_links():
    x = alerts.toast_xml("A & B", "line1\nline2", "http://127.0.0.1:8787/", "https://x.edu/?a=1&b=2")
    assert "A &amp; B" in x and "Open task" in x and "a=1&amp;b=2" in x and x.count("<text>") == 3


def test_hermes_chat_platform():
    from agent.alerts import hermes_chat

    assert hermes_chat({}) == ""
    assert hermes_chat({"hermes_chat": "Discord"}) == "discord"
    assert hermes_chat({"telegram": True}) == "telegram"


def test_discord_channel_routing():
    from agent.alerts import chat_target

    assert chat_target("discord", "due", {}) == "discord:#tasks"
    assert chat_target("discord", "breaking", {"alerts": {"channels": {"breaking": "#world"}}}) == "discord:#world"
    assert chat_target("discord", "custom", {"alerts": {"channels": {"custom": ""}}}) == "discord"
    assert chat_target("telegram", "due", {}) == "telegram"


def test_chat_links_use_public_url():
    from agent.alerts import chat_links

    cfg = {"server": {"public_url": "https://pc.example.ts.net/hermes/"}}
    al = {
        "kind": "due",
        "url": "https://canvas.example/a/1",
        "task": {"source": "notion", "key": "k1", "title": "Essay"},
    }
    s = chat_links(al, cfg)
    assert "Mark done: <https://pc.example.ts.net/hermes/a/done?t=" in s and "127.0.0.1" not in s
    assert "Open: <https://canvas.example/a/1>" in s
    assert chat_links({"kind": "market"}, {}) == ""


def test_done_link_ignores_previewers():
    from types import SimpleNamespace

    from agent import tasks

    bot = SimpleNamespace(headers={"user-agent": "Mozilla/5.0 (compatible; Discordbot/2.0)"})
    r = tasks.link_done("bad", bot)
    assert r.status_code == 200 and b"browser" in r.body
    person = SimpleNamespace(headers={"user-agent": "Mozilla/5.0 (iPhone)"})
    assert tasks.link_done("bad", person).status_code == 400
