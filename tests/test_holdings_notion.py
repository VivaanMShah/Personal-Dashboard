import json

import pytest

from agent import markets, sources


@pytest.fixture
def hfile(tmp_path, monkeypatch):
    f = tmp_path / "holdings.json"
    monkeypatch.setattr(markets, "HOLDINGS_FILE", f)
    markets._cache.update(at=0, key=None, quotes={})
    return f


def fake_fetch(symbols):
    px = {"AAA": (110.0, 10.0), "BBB": (50.0, -50.0)}
    return [
        {"symbol": s, "name": s, "price": px[s][0], "change_pct": px[s][1], "asof": "2026-12-02"}
        for s in symbols
        if s in px
    ]


def test_holdings_math(hfile):
    hfile.write_text(
        json.dumps(
            {
                "cash": 5,
                "positions": [
                    {"symbol": "AAA", "shares": 2, "avg_cost": 100},
                    {"symbol": "BBB", "shares": 1, "avg_cost": None},
                    {"symbol": "ZZZ", "shares": 3, "avg_cost": 1},
                ],
            }
        )
    )
    b = markets.build_holdings(fake_fetch)
    rows = {r["symbol"]: r for r in b["positions"]}
    assert rows["AAA"]["value"] == 220 and rows["AAA"]["total_pl"] == 20 and rows["AAA"]["total_pct"] == 10
    assert rows["AAA"]["day_pl"] == 20  # 220 now, 200 yesterday
    assert rows["BBB"]["total_pl"] is None and rows["BBB"]["day_pl"] == -50
    assert rows["ZZZ"]["price"] is None  # no quote: listed, not counted
    t = b["totals"]
    assert t["value"] == 275 and t["invested"] == 270 and t["day_pl"] == -30 and t["total_pl"] == 20
    assert b["positions"][0]["symbol"] == "AAA"  # biggest first


def test_holdings_validate_and_save(hfile):
    d = markets.save_positions(
        [
            {"symbol": "aapl", "shares": "2", "avg_cost": ""},
            {"symbol": "AAPL", "shares": 1},
            {"symbol": "X", "shares": 0},
            {"symbol": "", "shares": 1},
            "junk",
        ]
    )
    assert d["positions"] == [{"symbol": "AAPL", "shares": 2.0, "avg_cost": None}]


def test_holdings_empty(hfile):
    assert markets.build_holdings(fake_fetch)["positions"] == []


CFG = {
    "notion": {
        "token": "t",
        "database_id": "db",
        "title_prop": "Task Name",
        "date_prop": "Due Date",
        "status_prop": "Status",
        "priority_prop": "Priority",
        "type_prop": "Task Type",
        "new_status": "Not started",
        "done_values": ["Complete", "Done"],
    }
}
META = {
    "title": "Task Name",
    "status_kind": "status",
    "statuses": ["Not started", "Done"],
    "priorities": ["High", "Low"],
    "types": ["OSU"],
    "has_date": True,
}


class Resp:
    status_code = 200

    def __init__(self, j):
        self._j = j

    def json(self):
        return self._j


def test_notion_create_builds_properties(monkeypatch):
    monkeypatch.setattr(sources, "meta", lambda cfg: META)
    sent = {}
    monkeypatch.setattr(
        sources.requests,
        "post",
        lambda url, headers, json, timeout: sent.update(url=url, body=json) or Resp({"id": "p1", "url": "u"}),
    )
    out = sources.create(CFG, "  Study  ", "2026-12-04T15:00", "High", "Nope")
    p = sent["body"]["properties"]
    assert out == {"id": "p1", "url": "u"} and sent["url"].endswith("/pages")
    assert p["Task Name"]["title"][0]["text"]["content"] == "Study"
    assert (
        p["Due Date"]["date"]["start"].startswith("2026-12-04T15:00") and len(p["Due Date"]["date"]["start"]) > 16
    )  # has offset
    assert p["Priority"] == {"select": {"name": "High"}} and "Task Type" not in p  # unknown option dropped
    assert p["Status"] == {"status": {"name": "Not started"}}


def test_notion_done_status_and_set(monkeypatch):
    monkeypatch.setattr(sources, "meta", lambda cfg: META)
    assert sources.done_status(CFG) == "Done"  # "Complete" isn't a real option here
    sent = {}
    monkeypatch.setattr(
        sources.requests, "patch", lambda url, headers, json, timeout: sent.update(url=url, body=json) or Resp({})
    )
    sources.set_status(CFG, "abc", "Done")
    assert sent["body"] == {"properties": {"Status": {"status": {"name": "Done"}}}}
    with pytest.raises(RuntimeError):
        sources.set_status(CFG, "abc", "Bogus")


def test_notion_date_only():
    assert sources._date("2026-12-04") == {"start": "2026-12-04"}
    assert sources._date(None) is None


def test_notion_update_only_sends_changes(monkeypatch):
    monkeypatch.setattr(sources, "meta", lambda cfg: META)
    sent = {}
    monkeypatch.setattr(
        sources.requests, "patch", lambda url, headers, json, timeout: sent.update(url=url, body=json) or Resp({})
    )
    sources.update(CFG, "pg", due="2026-12-09")
    assert sent["body"] == {"properties": {"Due Date": {"date": {"start": "2026-12-09"}}}}
    sources.update(CFG, "pg", title="New", priority=None, task_type="OSU", status="Done")
    p = sent["body"]["properties"]
    assert p["Task Name"]["title"][0]["text"]["content"] == "New" and p["Priority"] == {"select": None}
    assert (
        p["Task Type"] == {"select": {"name": "OSU"}}
        and p["Status"] == {"status": {"name": "Done"}}
        and "Due Date" not in p
    )
    sources.update(CFG, "pg", due=None)
    assert sent["body"]["properties"]["Due Date"] == {"date": None}
    with pytest.raises(RuntimeError):
        sources.update(CFG, "pg", priority="Urgent")
    with pytest.raises(RuntimeError):
        sources.update(CFG, "pg", title="  ")
    assert sources.update(CFG, "pg") is False
