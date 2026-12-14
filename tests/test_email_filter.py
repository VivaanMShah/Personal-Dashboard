import json

import pytest

from agent import email_filter as ef


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(ef, "RULES", tmp_path / "rules.json")
    monkeypatch.setattr(ef, "SEEN", tmp_path / "seen.json")


R0 = {"always": [], "never": []}


def test_bulk_signals_are_filtered():
    person = {"From": "Dr. Jane Smith <smith.123@osu.edu>"}
    assert ef.rule_check(person, ["INBOX", "UNREAD"], R0) is None
    assert ef.rule_check(person, ["CATEGORY_PROMOTIONS"], R0) == "promotion"
    assert ef.rule_check({**person, "List-Unsubscribe": "<mailto:x>"}, [], R0) == "newsletter / mailing list"
    assert ef.rule_check({**person, "Precedence": "bulk"}, [], R0) == "bulk mail"
    assert ef.rule_check({**person, "Auto-Submitted": "auto-generated"}, [], R0) == "automated"
    assert ef.rule_check({"From": "Kalshi <no-reply@kalshi.com>"}, [], R0) == "automated sender"
    assert ef.rule_check({"From": "SA Breaking News <x@y.com>"}, [], R0) == "automated sender"
    # names that merely contain robot-ish words still count as people
    assert ef.rule_check({"From": "Pat Example <pat.example@gmail.com>"}, [], R0) is None


def test_rules_override():
    ef.save_rule("@osu.edu", "always")
    ef.save_rule("spammy@gmail.com", "never")
    r = ef.load_rules()
    assert ef.rule_check({"From": "Carmen <notifications@osu.edu>"}, ["CATEGORY_UPDATES"], r) is None
    assert ef.rule_check({"From": "Pal <spammy@gmail.com>"}, [], r) == "you muted this sender"
    ef.save_rule("@osu.edu", "clear")
    assert ef.load_rules()["always"] == []
    with pytest.raises(ValueError):
        ef.save_rule("not an address", "always")


def test_apply_rules_moves_mail():
    ef.save_rule("news@ok.com", "always")
    ef.save_rule("bob@x.com", "never")
    snap = {"email": [{"id": "1", "from_email": "bob@x.com"}],
            "email_hidden": [{"id": "2", "from_email": "news@ok.com", "hidden": "automated sender"}]}
    ef.apply_rules(snap)
    assert [m["id"] for m in snap["email"]] == ["2"] and "hidden" not in snap["email"][0]
    assert snap["email_hidden"][0]["hidden"] == "you muted this sender"


MSGS = [{"id": "a", "from": "Prof", "from_email": "p@osu.edu", "title": "HW 4 extension", "snippet": "..."},
        {"id": "b", "from": "Rando", "from_email": "r@x.com", "title": "Buy now", "snippet": "..."}]


def test_judge_caches_and_parses():
    calls = []

    def llm(prompt, cfg):
        calls.append(prompt)
        return json.dumps([{"id": "a", "relevant": True, "why": "class deadline", "summary": "HW 4 moved to Fri"},
                           {"id": "b", "relevant": False, "why": "cold sales"}])

    v = ef.judge(MSGS, {}, llm)
    assert v["a"]["relevant"] and v["a"]["summary"] == "HW 4 moved to Fri" and not v["b"]["relevant"]
    ef.judge(MSGS, {}, llm)
    assert len(calls) == 1  # second time comes from the cache


def test_judge_defaults_to_showing_when_model_fails():
    def boom(prompt, cfg):
        raise RuntimeError("offline")

    v = ef.judge(MSGS[:1], {}, boom)
    assert v["a"]["relevant"] is True
