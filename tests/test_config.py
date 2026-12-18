"""The Settings page and the agent on/off switch."""

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
import requests
from fastapi import HTTPException

from agent import config, power

# Settings page

TOML = """# top
[ical]
canvas = "https://x.edu/a#b.ics"  # feed
days_ahead = 21   # how far

[breaking]
topics = [
  "AI",   # one
  "Fed",
]
keep_at = 6

[[routines]]
name = "morning"
"""


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    (tmp_path / "config.toml").write_text(TOML, encoding="utf-8")
    return tmp_path / "config.toml"


def test_edits_keep_comments_and_everything_else(cfg):
    config.set_values(
        [
            ("ical", "days_ahead", 30),
            ("breaking", "topics", ["Nvidia"]),
            ("invest", "enabled", True),
        ]
    )
    d = tomllib.loads(cfg.read_text(encoding="utf-8"))
    assert d["ical"] == {"canvas": "https://x.edu/a#b.ics", "days_ahead": 30}
    assert d["breaking"] == {"topics": ["Nvidia"], "keep_at": 6} and d["invest"] == {"enabled": True}
    assert d["routines"] == [{"name": "morning"}]
    t = cfg.read_text(encoding="utf-8")
    assert "# feed" in t and "# how far" in t and "# top" in t


def test_secrets_go_to_env_not_config(cfg):
    link = 'https://x.edu/"q"#é.ics'
    config.save([{"section": "notion", "key": "token", "value": "ntn_1"}])
    config.set_values([("ical", "canvas", link), ("ical", "days_ahead", 30)])
    t = cfg.read_text(encoding="utf-8")
    assert "x.edu" not in t and "ntn_1" not in t and "# feed" in t
    c = config.load()
    assert c["ical"] == {"canvas": link, "days_ahead": 30} and c["notion"]["token"] == "ntn_1"
    config.save([{"section": "notion", "key": "token", "value": ""}])  # Remove on the Settings page
    assert "NOTION" not in (cfg.parent / ".env").read_text(encoding="utf-8") and "notion" not in config.load()


def test_old_config_secrets_are_moved(cfg):
    assert config.move_secrets() == 1 and config.move_secrets() == 0
    assert "x.edu" not in cfg.read_text(encoding="utf-8")
    assert config.load()["ical"]["canvas"] == "https://x.edu/a#b.ics"


def test_env_written_by_hand(cfg):
    env = cfg.parent / ".env"
    env.write_text("# mine\nOTHER=1\nDASH_NOTION_TOKEN=abc # note\nDASH_ICAL_CANVAS='https://y.edu/a#b'\n", "utf-8")
    c = config.load()
    assert c["notion"]["token"] == "abc" and c["ical"]["canvas"] == "https://y.edu/a#b"
    config.set_value("notion", "token", "new")
    assert env.read_text(encoding="utf-8").startswith("# mine\nOTHER=1\nDASH_NOTION_TOKEN=")


def test_example_env_lists_every_secret():
    text = (Path(__file__).parent.parent / ".env.example").read_text(encoding="utf-8")
    names = {ln.split("=")[0] for ln in text.splitlines() if ln.startswith("DASH_")}
    assert names == {config.env_name(*f) for f in config.secret_fields()}


def test_git_ignores_everything_personal():
    """If one of these fails, a push could publish your keys or data."""
    root = Path(__file__).parent.parent
    if not (root / ".git").exists() or not shutil.which("git"):
        pytest.skip("not a git checkout")
    git = lambda *a: subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True).stdout.split()  # noqa: E731
    private = [".env", ".env.tmp", "config.toml", "config.tmp.toml", "data/holdings.json", "data/tasks.db"]
    private += ["secrets/google_token.json", "data/snapshot.json", "data/chats/a.json"]
    assert set(git("check-ignore", "--no-index", *private)) == set(private)
    tracked = [f for f in git("ls-files") if f.startswith(("data/", "secrets/")) or f in (".env", "config.toml")]
    assert tracked == []


def test_secrets_never_come_back(cfg):
    g = config.view(config.load())
    f = next(x for grp in g for x in grp["fields"] if x["key"] == "canvas")
    assert f["set"] is True and "value" not in f and "x.edu" not in str(g)


@pytest.mark.parametrize(
    "s,k,v",
    [
        ("basalt", "start_cmd", "calc.exe"),
        ("basalt", "host", "0.0.0.0"),
        ("cloud", "url", "http://api.example.com/v1"),
        ("server", "host", "0.0.0.0"),
        ("ical", "canvas", "http://x/a.ics"),
        ("ical", "days_ahead", "nan"),
        ("ical", "days_ahead", 900),
        ("alerts", "quiet_hours", "late"),
        ("alerts", "hermes_chat", "sms"),
        ("autopilot", "enabled", "yes"),
        ("notion", "token", "a\nb"),
        ("notion", "database_id", "nope"),
    ],
)
def test_refuses(cfg, s, k, v):
    with pytest.raises(ValueError):
        config.save([{"section": "ical", "key": "days_ahead", "value": 5}, {"section": s, "key": k, "value": v}])
    assert cfg.read_text(encoding="utf-8") == TOML  # the good half wasn't written either


def test_cleans_pasted_values():
    i = "0123456789abcdef0123456789abcdef"
    assert config.clean("notion", "database_id", f"https://www.notion.so/me/Tasks-{i}?v={'f' * 32}") == i
    assert config.clean("ical", "canvas", " webcal://x.edu/a.ics ") == "https://x.edu/a.ics"
    assert config.clean("breaking", "topics", "AI, Fed,, AI") == ["AI", "Fed"]


def test_connection_errors_hide_the_link(monkeypatch):
    from agent import sources

    def boom(*a, **kw):
        raise requests.ConnectionError("https://x.edu/private.ics refused")

    monkeypatch.setattr(sources.requests, "get", boom)
    r = config.test("ical", {"ical": {"canvas": "https://x.edu/private.ics"}})
    assert r["ok"] is False and "private" not in r["message"]


def test_other_sites_are_refused():
    with pytest.raises(HTTPException):
        config.own_page(x_dash=None, sec_fetch_site="cross-site")
    config.own_page(x_dash="1", sec_fetch_site=None)
    config.own_page(x_dash=None, sec_fetch_site="same-origin")


def test_expired_google_sign_in_can_be_redone(monkeypatch, tmp_path):
    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    from agent import sources

    class Old:
        valid, expired, refresh_token = False, True, "r"

        def refresh(self, _):
            raise RefreshError("invalid_grant")

    class New:
        def to_json(self):
            return "{}"

    class Flow:
        def run_local_server(self, port):
            return New()

    monkeypatch.setattr(sources, "TOKEN", tmp_path / "t.json")
    (tmp_path / "t.json").write_text("old")
    monkeypatch.setattr(Credentials, "from_authorized_user_file", lambda *a: Old())
    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file", lambda *a: Flow())
    cfg = {"google": {"credentials_file": "x"}}
    with pytest.raises(RuntimeError, match="expired"):
        sources.get_creds(cfg)
    assert isinstance(sources.get_creds(cfg, interactive=True), New)
    assert (tmp_path / "t.json").read_text() == "{}"


# Agent on/off


@pytest.fixture
def calls(monkeypatch):
    c = []
    monkeypatch.setattr(power.acp, "hermes_cli", lambda cfg, *a, **k: c.append(a))
    monkeypatch.setattr(power.llm, "start", lambda cfg: c.append("model on"))
    monkeypatch.setattr(power, "_stop_model", lambda cfg: c.append("model off"))
    monkeypatch.setattr(power, "status", lambda cfg: {})
    monkeypatch.setattr(power.time, "sleep", lambda s: None)
    return c


def bot(monkeypatch, state):
    monkeypatch.setattr(power, "bot_status", lambda: {"state": state, "bots": []})


def test_bot_only_acts_when_needed(calls, monkeypatch):
    bot(monkeypatch, "on")
    power.switch({}, "bot", True)
    assert calls == []
    power.switch({}, "bot", False)
    power.switch({}, "bot", False, force=True)
    assert calls == [("gateway", "stop"), ("gateway", "stop", "-y")]
    bot(monkeypatch, "off")
    power.switch({}, "bot", True)
    assert calls[-1] == ("gateway", "start")


def test_one_failure_doesnt_block_the_other(calls, monkeypatch):
    bot(monkeypatch, "off")
    monkeypatch.setattr(power.llm, "start", lambda cfg: (_ for _ in ()).throw(ValueError("no start_cmd")))
    r = power.switch({}, "all", True)
    assert r["errors"]["model"] == "no start_cmd" and calls == [("gateway", "start")]


def test_bot_status_checks_the_process(monkeypatch, tmp_path):
    monkeypatch.setattr(power, "_hermes_home", lambda: tmp_path)
    assert power.bot_status()["state"] == "off"
    (tmp_path / "gateway_state.json").write_text(
        json.dumps({"pid": 5, "gateway_state": "running", "platforms": {"discord": {"state": "connected"}}})
    )
    monkeypatch.setattr(power.llm, "_alive", lambda pid: False)  # stale file after a crash
    assert power.bot_status()["state"] == "off"
    monkeypatch.setattr(power.llm, "_alive", lambda pid: True)
    assert power.bot_status()["bots"] == [{"name": "discord", "state": "connected"}]


def test_route_needs_the_header(calls, monkeypatch):
    bot(monkeypatch, "off")
    with pytest.raises(HTTPException) as e:
        power.set_power(power.PowerIn(on=True), x_dash=None)
    assert e.value.status_code == 403 and calls == []
    power.set_power(power.PowerIn(on=True, what="bot"), x_dash="1")
    assert calls == [("gateway", "start")]
    with pytest.raises(ValueError):
        power.PowerIn(on=True, what="pc")


def test_cloud_model_is_only_used_when_switched_on(monkeypatch):
    from agent import llm

    monkeypatch.setattr(llm, "find", lambda cfg, fresh=False: None)
    cfg = {"cloud": {"enabled": False, "url": "https://api.example.com/v1", "model": "m", "api_key": "k"}}
    assert llm.pick(cfg) is None
    cfg["cloud"]["enabled"] = True
    c = llm.client(cfg)
    assert llm.pick(cfg)["kind"] == "cloud" and c.url == "https://api.example.com" and c.temperature is None


def test_prompts_use_the_name_from_settings():
    cfg = {"you": {"name": "Sam", "about": "nurse {who} likes F1"}}
    assert config.personal("{name}'s day. About: {about}. {now}", cfg) == "Sam's day. About: nurse who likes F1. {now}"
    assert config.me({})["name"] == "the user"
