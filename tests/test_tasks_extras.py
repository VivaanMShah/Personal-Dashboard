"""Assignment types, "mark as submitted", and news summaries."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import store  # noqa: E402
from agent.sources import news  # noqa: E402
from agent.sources.carmen import kind_of  # noqa: E402


@pytest.mark.parametrize("title,kind", [
    ("SDP 4", "project"), ("Project #10", "project"), ("POST LAB 11", "lab"), ("Homework #22", "homework"),
    ("Midterm 2", "exam"), ("Final Exam", "exam"), ("Quiz 7", "quiz"), ("Reading ch 4", "reading"),
    ("Assignment: Revisit Plan", "homework"), ("Collaborate", "assignment"), ("Labor economics essay", "assignment"),
])
def test_kind_from_title(title, kind):
    assert kind_of(title) == kind


def test_kind_prefers_canvas_type():
    assert kind_of("Week 3", "quiz") == "quiz"
    assert kind_of("Week 3", "discussion_topic") == "discussion"


def test_dismiss_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "tasks.db")
    t = {"source": "carmen", "title": "EWA 11", "due": "2026-12-11T22:00:00+00:00"}
    k = store.task_key(t)
    assert k == "carmen|EWA 11|2026-12-11T22:00"
    store.dismiss(k, t["title"])
    assert k in store.dismissed_keys() and store.dismissed_today() == 1
    store.undismiss(k)
    assert k not in store.dismissed_keys()


def test_news_summary_strips_html_and_trims():
    e = {"title": "Big story", "summary": "<p>Stocks &amp; bonds <b>rallied</b> today " + "word " * 80 + "</p>"}
    s = news._summary(e)
    assert s.startswith("Stocks & bonds rallied today") and s.endswith("…") and len(s) <= 241 and "<" not in s


def test_news_summary_skips_title_echo_and_finds_image():
    assert news._summary({"title": "Same headline here", "summary": "Same headline here"}) == ""
    assert news._image({"media_thumbnail": [{"url": "https://x/img.jpg"}]}) == "https://x/img.jpg"
    assert news._image({"links": [{"type": "image/jpeg", "href": "https://x/b.jpg"}]}) == "https://x/b.jpg"
    assert news._image({}) is None
    assert news._short("US Top News and Analysis", "https://www.cnbc.com/id/1/rss.html") == "CNBC"
