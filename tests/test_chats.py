import pytest
from fastapi import HTTPException

from agent.routes import chats as chats_api


@pytest.fixture
def disk(tmp_path, monkeypatch):
    monkeypatch.setattr(chats_api, "DIR", tmp_path / "chats")
    monkeypatch.setattr(chats_api, "TRASH", tmp_path / "chats" / "deleted")
    return tmp_path


def test_save_list_delete(disk):
    chat = {"id": "abc1", "title": "Plans", "at": 5, "messages": [{"role": "user", "content": "hi", "live": True}]}
    chats_api.save_chat("abc1", dict(chat))
    chats_api.save_chat("abc2", {**chat, "id": "abc2", "at": 9})
    got = chats_api.list_chats()["chats"]
    assert [x["id"] for x in got] == ["abc2", "abc1"]          # newest first
    assert "live" not in got[1]["messages"][0]                  # streaming flag isn't stored
    chats_api.delete_chat("abc1")
    assert [x["id"] for x in chats_api.list_chats()["chats"]] == ["abc2"]
    assert list((disk / "chats" / "deleted").glob("abc1-*.json"))  # moved, not erased


def test_rejects_bad_ids(disk):
    with pytest.raises(HTTPException):
        chats_api.save_chat("../x", {"id": "../x", "messages": []})
    with pytest.raises(HTTPException):
        chats_api.save_chat("abc", {"id": "other", "messages": []})


def test_skips_broken_file(disk):
    chats_api.save_chat("ok1", {"id": "ok1", "at": 1, "messages": []})
    (disk / "chats" / "bad1.json").write_text("{half", encoding="utf-8")
    assert [x["id"] for x in chats_api.list_chats()["chats"]] == ["ok1"]
