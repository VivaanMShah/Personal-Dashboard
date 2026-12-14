from agent.chat import rag, web

SNAP = {
    "tasks": [{"title": "Homework 10", "due": "2026-12-08T23:59", "course": "MATH 4181H", "source": "carmen"},
              {"title": "SDP 5", "due": "2026-12-07T12:25", "course": "ENGR 1281", "source": "carmen"}],
    "email": [{"from": "Prof Lee", "title": "Office hours moved", "date": "Dec 4", "summary": "Now Thursday 3pm"}],
    "news_market": [{"title": "Nvidia falls on export news", "source": "CNBC", "published": "Dec 4"}],
    "market": [{"symbol": "NVDA", "name": "Nvidia", "price": 138.8, "change_pct": -7.8, "asof": "2026-12-04"}],
}


def test_search_finds_the_right_kind():
    hits = rag.search("when is math homework due", SNAP, k=3)
    assert hits[0]["kind"] == "task" and hits[0]["title"] == "Homework 10"
    assert rag.search("office hours", SNAP, k=1)[0]["kind"] == "email"


def test_kind_filter_and_empty_query():
    assert all(h["kind"] == "quote" for h in rag.search("nvidia", SNAP, kinds={"quote"}))
    assert rag.search("the and of", SNAP) == []


def test_prompt_block_mentions_matches():
    block = rag.prompt_block("nvidia price", SNAP)
    assert "NVDA" in block and block.startswith("FROM THE DASHBOARD")


def test_fetch_refuses_local_addresses():
    for url in ("http://127.0.0.1:8787/", "http://localhost:8081/v1/models", "http://192.168.1.1/", "file:///C:/x"):
        assert not web._public(url)
