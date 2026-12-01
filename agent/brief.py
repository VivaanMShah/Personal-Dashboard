"""The only part that spends Claude tokens.

Token savings:
- Python collects everything. Claude only sees a ~1.5k token digest of titles.
- Skipped if nothing changed since the last brief (hash check).
- Skipped during quiet hours and if the last brief is under `min_hours` old.
- Runs `claude -p` on Haiku with no tools and a tiny system prompt.
"""
import hashlib
import json
import shutil
import subprocess
from datetime import datetime

from .config import DATA

STATE = DATA / "brief_state.json"

SYSTEM = "You write a short personal briefing. Plain text, no preamble, no markdown headers."
PROMPT = """It is {now}. From the data below, write at most 150 words in this exact format:

TODAY: 3 bullets, the most urgent things to do (deadlines first, mention due time).
EMAIL: 1-3 bullets, only emails that need a reply or action. Write "nothing urgent" if none.
MARKET: 2 short lines on what moved and the likely reason from the headlines.
WORLD: 2 short lines on the biggest stories.

Be direct. No filler.

DATA:
{digest}"""


def _fmt_due(d):
    return (d or "")[:16].replace("T", " ")


def digest(snap):
    L = ["# tasks"]
    for t in snap["tasks"][:25]:
        extra = t.get("course") or ""
        tag = f"mine #{t['id']}" if t['source'] == 'mine' else t['source']
        L.append(f"- [{tag}] {t['title']} | due {_fmt_due(t.get('due')) or 'none'} {extra}".rstrip())
    L.append("# email")
    for e in snap["email"][:15]:
        L.append(f"- {e.get('from','')}: {e['title']} — {e.get('snippet','')[:80]}")
    L.append("# market (daily % change)")
    L.append(", ".join(f"{q['name']} {q['change_pct']:+.2f}%" for q in snap["market"]))
    L.append("# market headlines")
    L += [f"- {n['title']}" for n in snap["news_market"][:15]]
    L.append("# world headlines")
    L += [f"- {n['title']}" for n in snap["news_world"][:15]]
    return "\n".join(L)


def _load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def _claude_cmd():
    exe = shutil.which("claude") or shutil.which("claude.cmd")
    if not exe:  # scheduled tasks may not see the user PATH
        from pathlib import Path
        for c in (Path.home() / ".local/bin/claude.exe", Path.home() / "AppData/Roaming/npm/claude.cmd"):
            if c.exists():
                return str(c)
        raise RuntimeError("claude CLI not found on PATH")
    return exe


def _clean_env():
    """Drop session vars inherited from a parent Claude app so the CLI uses its own login."""
    import os
    return {k: v for k, v in os.environ.items()
            if not (k.startswith("CLAUDE_CODE_") or k in ("CLAUDECODE", "ANTHROPIC_BASE_URL", "CLAUDE_PID"))}


def _run_claude(exe, model, prompt, system=SYSTEM):
    lean = [exe, "-p", "--model", model, "--output-format", "text", "--system-prompt", system, "--tools", ""]
    plain = [exe, "-p", "--model", model, "--output-format", "text"]
    last_err = ""
    for cmd in (lean, plain):  # fall back if this CLI version lacks a flag
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                           timeout=180, cwd=str(DATA), env=_clean_env())
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
        last_err = (r.stderr or r.stdout).strip()[:300]
    raise RuntimeError(f"claude failed: {last_err}")


def maybe_brief(snap, cfg, force=False):
    b = cfg.get("brief", {})
    state = _load_state()
    prev = {"text": state.get("text"), "at": state.get("at"), "skipped": None}
    if not b.get("enabled", True):
        return {**prev, "skipped": "disabled"}

    d = digest(snap)
    h = hashlib.sha1(d.encode()).hexdigest()
    now = datetime.now()
    if not force:
        q = b.get("quiet_hours", [1, 7])
        if q[0] <= now.hour < q[1]:
            return {**prev, "skipped": "quiet hours"}
        if state.get("hash") == h:
            return {**prev, "skipped": "no changes"}
        if state.get("at"):
            age = (now - datetime.fromisoformat(state["at"])).total_seconds() / 3600
            if age < b.get("min_hours", 2):
                return {**prev, "skipped": f"last brief {age:.1f}h ago"}

    text = _run_claude(_claude_cmd(), b.get("model", "haiku"),
                       PROMPT.format(now=now.strftime("%a %b %d %Y, %I:%M %p"), digest=d))
    state = {"text": text, "at": now.isoformat(timespec="seconds"), "hash": h, "digest_chars": len(d)}
    STATE.write_text(json.dumps(state))
    return {"text": text, "at": state["at"], "skipped": None}


ASK_SYSTEM = ("You are Vivaan's personal assistant inside his dashboard. Answer from the dashboard data given. "
              "Be short and direct, plain text, no markdown headers. Put a date on any market or news info.")


def ask(question, snap, history, cfg):
    """One Claude call for the page's chat box. Sends the small digest, not the raw snapshot."""
    now = datetime.now().strftime("%a %b %d %Y, %I:%M %p")
    past = "\n".join(f"{m['role']}: {m['content']}" for m in history[-6:])
    prompt = (f"It is {now}.\n\nDASHBOARD DATA:\n{digest(snap)}\n\n"
              f"CONVERSATION SO FAR:\n{past}\n\nuser: {question}")
    model = cfg.get("claude", {}).get("model") or cfg.get("brief", {}).get("model", "haiku")
    return _run_claude(_claude_cmd(), model, prompt, system=ASK_SYSTEM)
