"""Your own tasks: add, done, undo, dismiss."""

import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import (
    sources,  # noqa: E402
    tasks,  # noqa: E402
)
from agent.sources import kind_of  # noqa: E402


@pytest.mark.parametrize(
    "title,kind",
    [
        ("SDP 4", "project"),
        ("Project #10", "project"),
        ("POST LAB 11", "lab"),
        ("Homework #22", "homework"),
        ("Midterm 2", "exam"),
        ("Final Exam", "exam"),
        ("Quiz 7", "quiz"),
        ("Reading ch 4", "reading"),
        ("Assignment: Revisit Plan", "homework"),
        ("Collaborate", "assignment"),
        ("Labor economics essay", "assignment"),
    ],
)
def test_kind_from_title(title, kind):
    assert kind_of(title) == kind


def test_edit_and_finished_list(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, "DB", tmp_path / "tasks.db")
    i = tasks.add_task("Essay", "2026-12-20")
    tasks.edit(i, {"title": " Essay 2 ", "due": "2026-12-21T17:00", "priority": 1})
    t = tasks.list_tasks()[0]
    assert (t["title"], t["due"], t["priority"]) == ("Essay 2", "2026-12-21T17:00", 1)
    tasks.edit(i, {"due": None})
    assert tasks.list_tasks()[0]["due"] is None and tasks.list_tasks()[0]["title"] == "Essay 2"
    for bad, code in (({"due": "friday"}, 400), ({"title": " "}, 400)):
        with pytest.raises(HTTPException) as e:
            tasks.edit(i, bad)
        assert e.value.status_code == code
    with pytest.raises(HTTPException) as e:
        tasks.edit(999, {"title": "x"})
    assert e.value.status_code == 404
    tasks.set_done(i)
    assert [x["title"] for x in tasks.done_list()["tasks"]] == ["Essay 2"]


def test_dismiss_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, "DB", tmp_path / "tasks.db")
    t = {"source": "canvas", "title": "EWA 11", "due": "2026-12-11T22:00:00+00:00"}
    k = tasks.task_key(t)
    assert k == "canvas|EWA 11|2026-12-11T22:00"
    tasks.dismiss(k, t["title"])
    assert k in tasks.dismissed_keys() and tasks.dismissed_today() == 1
    tasks.undismiss(k)
    assert k not in tasks.dismissed_keys()


def test_news_summary_strips_html_and_trims():
    e = {"title": "Big story", "summary": "<p>Stocks &amp; bonds <b>rallied</b> today " + "word " * 80 + "</p>"}
    s = sources._summary(e)
    assert s.startswith("Stocks & bonds rallied today") and s.endswith("…") and len(s) <= 241 and "<" not in s


def test_news_summary_skips_title_echo_and_finds_image():
    assert sources._summary({"title": "Same headline here", "summary": "Same headline here"}) == ""
    assert sources._image({"media_thumbnail": [{"url": "https://x/img.jpg"}]}) == "https://x/img.jpg"
    assert sources._image({"links": [{"type": "image/jpeg", "href": "https://x/b.jpg"}]}) == "https://x/b.jpg"
    assert sources._image({}) is None
    assert sources._short("US Top News and Analysis", "https://www.cnbc.com/id/1/rss.html") == "CNBC"
