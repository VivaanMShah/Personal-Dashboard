
import pytest

from agent import tasks
from agent import alerts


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
