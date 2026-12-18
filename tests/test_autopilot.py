"""Autopilot: event sensing (once each, no flood on first run), deadline effort math, headline matching, the playbook,
action validation/caps/undo, suggest mode, presence and the model's JSON."""

from datetime import datetime, timedelta

import pytest


@pytest.fixture
def ap(tmp_path, monkeypatch):
    from agent import autopilot

    monkeypatch.setattr(autopilot, "FILE", tmp_path / "ap.json")
    monkeypatch.setattr(autopilot, "_vol", lambda s, st: 2.0)
    monkeypatch.setattr(
        autopilot, "_names", lambda syms, st: {"RKLB": "Rocket Lab Corporation", "INTR": "Inter & Co. Inc."}
    )
    monkeypatch.setattr(autopilot, "_market_open", lambda now=None: False)
    monkeypatch.setattr(autopilot, "_world", lambda *a: [])
    return autopilot


NOW = datetime(2026, 12, 8, 12, 0)


def snap(**kw):
    s = {"tasks": [], "calendar": [], "email": [], "watchlist": [], "brief": {}}
    s.update(kw)
    return s


def test_effort_and_crunch(ap):
    assert ap.effort_hours({"title": "Final exam review"}) == 8.0
    assert ap.effort_hours({"title": "EWA 11"}) == 2.5
    assert ap.crunch_stage(3, 2.5) == 3 and ap.crunch_stage(10, 2.5) == 2 and ap.crunch_stage(100, 2.5) == 0
    assert ap.crunch_stage(30, 8) == 2  # an exam matters days out; homework doesn't


def test_about_matches_company_not_lookalikes(ap):
    assert ap.about("Rocket Lab wins NASA deal", "RKLB", "Rocket Lab Corporation")
    assert ap.about("RKLB slips overnight", "RKLB", "")
    assert not ap.about("International Bancshares reports cyber incident", "INTR", "Inter & Co. Inc.")
    assert ap.JUNK.search("SPY Dec 2026 704.000 call (SPY261209C00704000) Stock Price, News, Quote")


def test_sense_once_and_no_flood_on_boot(ap, monkeypatch):
    monkeypatch.setattr(ap, "_held", lambda: {})
    st = ap.load_state()
    t = {"source": "canvas", "title": "EWA 11", "due": (NOW + timedelta(hours=3)).isoformat()}
    s = snap(tasks=[t])
    assert ap.sense(s, NOW, st, {}) == []  # first run only learns
    t2 = {"source": "canvas", "title": "Quiz 4", "due": (NOW + timedelta(hours=2)).isoformat()}
    ev = ap.sense(snap(tasks=[t, t2]), NOW, st, {})
    assert [e["kind"] for e in ev] == ["deadline"] and ev[0]["stage"] == 3
    assert ap.sense(snap(tasks=[t, t2]), NOW, st, {}) == []  # each event once


def test_email_robots_skipped(ap):
    st = ap.load_state()
    st["booted"] = True
    mails = [
        {
            "id": "1",
            "from": "Prof Lee",
            "from_email": "lee@uni.edu",
            "title": "Can you confirm the lab time?",
            "unread": True,
        },
        {"id": "2", "from": "Shop", "from_email": "deals@shop.com", "title": "JUST LANDED: new items", "unread": True},
        {"id": "3", "from": "Chess", "from_email": "noreply@chess.com", "title": "new login", "unread": True},
    ]
    ev = ap.sense(snap(email=mails), NOW, st, {})
    assert [e["email_id"] for e in ev] == ["1"]


def test_unusual_move_vs_own_volatility(ap):
    st = ap.load_state()
    st["booted"] = True
    held = {"RKLB": {"symbol": "RKLB", "day_pct": -6.5}}
    ev = ap.sense(snap(watchlist=[{"symbol": "MSFT", "change_pct": 1.5}]), NOW, st, held)
    assert len(ev) == 1 and ev[0]["symbol"] == "RKLB" and ev[0]["z"] == 3.2 and ev[0]["held"]


def test_playbook_deadline_and_move(ap, monkeypatch):
    monkeypatch.setattr(ap, "_held", lambda: {"RKLB": {}})
    st = ap.load_state()
    t = {"source": "canvas", "title": "EWA 11", "due": "2026-12-08T15:00", "url": "https://x"}
    evs = [
        ap._ev("deadline", "crunch|k|3", "EWA 11 due in 3h", "~2.5h", 0.9, task=t, stage=3, hours_left=3, effort=2.5),
        ap._ev("move", "move|RKLB|d|3|dn", "RKLB -6.5%", "", 0.95, symbol="RKLB", z=3.2, held=True, change=-6.5),
    ]
    types = [a["type"] for a in ap.playbook(evs, snap(), st)]
    assert types.count("notify") == 2 and "idea" in types and "research" in types and types[-1] == "arrange"


def test_valid_rejects_unknown_targets(ap):
    s = snap(email=[{"id": "m1"}], watchlist=[{"symbol": "MSFT"}])
    assert ap.valid({"type": "research", "symbol": "GME"}, s, {}) is None
    assert ap.valid({"type": "research", "symbol": "msft"}, s, {})["symbol"] == "MSFT"
    assert ap.valid({"type": "draft_reply", "email_id": "zzz"}, s, {}) is None
    assert ap.valid({"type": "place_order", "symbol": "MSFT"}, s, {}) is None
    assert ap.valid({"type": "add_task", "title": "x", "due": "tomorrow"}, s, {})["due"] is None
    assert ap.valid({"type": "arrange", "order": ["email", "bogus"]}, s, {})["order"][0] == "email"


def test_act_caps_undo_and_suggest(ap, monkeypatch):
    from agent import tasks

    added, deleted = [], []
    monkeypatch.setattr(tasks, "add_task", lambda *a: added.append(a) or 41)
    monkeypatch.setattr(tasks, "delete_task", lambda i: deleted.append(i))
    st = ap.load_state()
    e = ap.act({"type": "add_task", "title": "Start EWA 11", "due": None, "priority": 1, "ref": "r1"}, st, snap(), {})
    assert (
        e["undo"] == {"task_id": 41}
        and ap.act({"type": "add_task", "title": "again", "ref": "r1"}, st, snap(), {}) is None
    )  # same ref
    ap.save_state(st)
    assert ap.resolve(e["id"], "undo")["status"] == "undone" and deleted == [41]
    st = ap.load_state()
    i = ap.act({"type": "add_task", "title": "Plan week", "ref": "r2"}, st, snap(), {}, mode="suggest")
    assert i["type"] == "idea" and i["status"] == "open" and i["action"]["type"] == "add_task" and len(added) == 1
    for n in range(ap.CAPS["insight"] + 2):
        ap.act({"type": "insight", "title": f"t{n}"}, st, snap(), {})
    assert ap._used(st, "insight") == ap.CAPS["insight"]


def test_presence_back_after_away(ap):
    st = ap.load_state()
    assert ap.presence(NOW, st, 600) == [] and st["presence"]["away_since"]
    back = ap.presence(NOW + timedelta(hours=6), st, 5)
    assert back and back[0]["kind"] == "back" and back[0]["away_h"] >= 6 and not st["presence"]["away_since"]


def test_should_think_and_parse(ap):
    small = [{"salience": 0.3, "kind": "email"}]
    assert (
        not ap.should_think(small)
        and ap.should_think(small * 4)
        and ap.should_think([{"salience": 0.9, "kind": "move"}])
    )
    assert ap.parse_actions('Sure!\n{"actions":[{"type":"insight","title":"x"}]}') == [
        {"type": "insight", "title": "x"}
    ]
    assert ap.parse_actions("nonsense") == []


def test_owns_needs_config(ap):
    assert not ap.owns({}) and ap.owns({"autopilot": {"enabled": True}})
    from agent import alerts

    cfg = {"alerts": {"due_reminders": [24, 3]}, "autopilot": {"enabled": True}}
    assert alerts.stages_for({}, cfg) == [24.0, 3.0]  # quiet (the default): the plain reminders do the warning
    cfg["autopilot"]["mode"] = "act"
    assert alerts.stages_for({}, cfg) == [3.0] and alerts.due_routines(cfg, NOW, {"ran": {}}) == []


def test_quiet_mode_only_speaks_when_you_come_back(ap, monkeypatch):
    monkeypatch.setattr(ap, "_held", lambda: {})
    monkeypatch.setattr(ap, "model_actions", lambda *a: pytest.fail("quiet mode must not call the model"))
    from agent import alerts, loops

    briefs, pushed = [], []
    monkeypatch.setattr(loops, "refresh_in_background", lambda **kw: briefs.append(kw))
    monkeypatch.setattr(alerts, "push", lambda a, cfg: pushed.append(a))
    cfg = {"autopilot": {"enabled": True}}
    st = ap.load_state()
    st["booted"] = True
    ap.save_state(st)
    t = {"source": "canvas", "title": "EWA 11", "due": (NOW + timedelta(hours=3)).isoformat()}
    assert ap.step(snap(tasks=[t]), NOW, cfg, idle=5)["acted"] == [] and not briefs and not pushed
    back = [ap._ev("back", "back|1", "Back", "", 1.0, away_h=8)]
    acted = ap.step(snap(tasks=[t]), NOW, cfg, idle=5, extra=back)["acted"]
    assert [a["type"] for a in acted] == ["brief", "notify"] and len(briefs) == len(pushed) == 1
    assert ap.due_summary(snap(tasks=[t]), NOW) == "1 due today: EWA 11"
    assert ap.load_state()["layout"] is None


def test_discover_scores_market_wide_and_marks_yours():
    from agent.invest import market

    q = lambda s, cap=5e10, price=50, **k: {
        "symbol": s,
        "shortName": s,
        "quoteType": "EQUITY",
        "marketCap": cap,
        "regularMarketPrice": price,
        "regularMarketChangePercent": 1.0,
        **k,
    }
    screens = {
        "undervalued_growth_stocks": [q("AAA", forwardPE=9, averageAnalystRating="1.5 - Buy"), q("TINY", cap=1e8)],
        "growth_technology_stocks": [q("AAA"), q("NVDA")],
        "most_actives": [q("BBB"), q("PENNY", price=2), q("SPYX", quoteType="ETF")],
    }
    rows = market.candidates(10, pull=lambda n: screens.get(n, []), mine={"NVDA"})
    syms = [r["symbol"] for r in rows]
    assert syms[0] == "AAA" and "TINY" not in syms and "PENNY" not in syms and "SPYX" not in syms
    assert next(r for r in rows if r["symbol"] == "NVDA")["yours"] and "already yours" in market.brief(rows)


def test_autopilot_research_outside_lists_and_ideas_after_close(ap, monkeypatch):
    monkeypatch.setattr(ap, "_leads", lambda: [{"symbol": "MU", "yours": False}])
    s = snap(watchlist=[{"symbol": "MSFT"}])
    assert ap.valid({"type": "research", "symbol": "MU"}, s, {})["symbol"] == "MU"  # a market lead, not on his lists
    assert ap.valid({"type": "research", "symbol": "ZZZZ"}, s, {}) is None
    assert ap.valid({"type": "research", "kind": "ideas"}, s, {})["symbol"] == ""
    acts = ap.playbook([ap._ev("market", "mkt|d|close", "US market closed", "", 0.6, open=False)], s, ap.load_state())
    assert any(a["type"] == "research" and a.get("kind") == "ideas" for a in acts)
