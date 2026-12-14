"""The Chat tab's modes and which agent runs each one.

chat / research / think -> Hermes (`hermes acp`, your default profile, so chats show up in Hermes too; its
                           config.yaml sets platform_toolsets.acp to no terminal, file or code tools)
code                    -> OpenCode (`opencode acp`) in the chat's folder, asking before every edit, command or fetch

ACP can't preload Hermes skills, so a mode's skills are named in a short instruction sent with the first
message after the mode is picked. Optional overrides in config.toml:
    [agents]
    hermes = 'C:\\...\\hermes.exe'     opencode = 'C:\\...\\opencode.cmd'
    hermes_profile = ""  (default)     code_dir = 'C:\\Github'
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from ..config import ROOT

BASE = ("You're the agent inside Vivaan's personal dashboard. The `dashboard` tools have his tasks, calendar, "
        "email, portfolio, market quotes, news and daily brief: use them instead of guessing. Put a date on any "
        "market or news info. Never place trades or move money. Keep answers short.")

MODES = {
    "chat": {"label": "Chat", "agent": "hermes", "effort": "low",
             "tip": "Hermes: quick answers, dashboard data, web search",
             "hint": "Mode: Chat. Answer briefly and conversationally."},
    "research": {"label": "Research", "agent": "hermes", "effort": "medium",
                 "tip": "Hermes with research skills: searches, reads sources, cites them",
                 "skills": ["arxiv", "grounded-citations", "blocked-page-recovery"],
                 "hint": "Mode: Research. Search the web and read the sources before answering. Cite every claim "
                         "with a link and say how recent each source is."},
    "think": {"label": "Think", "agent": "hermes", "effort": "high",
              "tip": "Hermes reasoning hard: slower, for problems that need care",
              "hint": "Mode: Think. Work through the problem carefully step by step, check your reasoning, then "
                      "give a clear answer."},
    "code": {"label": "Code", "agent": "opencode", "opencode_mode": "build",
             "tip": "OpenCode in the chat's folder: reads and edits code (asks before every edit and command)",
             "hint": "Mode: Code. You're working in the folder {cwd}. Explain what you change."},
}
DEFAULT = "chat"

# OpenCode edits files and runs commands without asking unless told otherwise
OPENCODE_PERMS = {"permission": {"edit": "ask", "bash": "ask", "webfetch": "ask", "external_directory": "ask"}}


def code_dir(cfg) -> str:
    return (cfg.get("agents") or {}).get("code_dir") or r"C:\Github"


def _exe(cfg, name: str, fallbacks: list[str]) -> str | None:
    want = (cfg.get("agents") or {}).get(name)
    for p in ([want] if want else []) + [os.path.expandvars(f) for f in fallbacks] + [shutil.which(name)]:
        if p and Path(p).exists():
            return str(p)
    return None


def command(cfg, agent: str) -> tuple[list[str], dict]:
    """The command line and extra environment that start `agent` as an ACP server."""
    if agent == "hermes":
        # %LOCALAPPDATA%\Microsoft\WindowsApps\hermes.exe is a store alias; the real one lives under hermes\bin
        exe = _exe(cfg, "hermes", [r"%LOCALAPPDATA%\hermes\bin\hermes.exe"])
        if not exe:
            raise FileNotFoundError("Hermes isn't installed (no hermes.exe found). Set [agents] hermes in config.toml.")
        profile = (cfg.get("agents") or {}).get("hermes_profile", "")
        check_acp_tools(profile)
        return [exe, "-p", profile, "acp"] if profile else [exe, "acp"], {}
    exe = _exe(cfg, "opencode", [r"%APPDATA%\npm\opencode.cmd"])
    if not exe:
        raise FileNotFoundError("OpenCode isn't installed (no opencode found). Set [agents] opencode in config.toml.")
    return [exe, "acp"], {"OPENCODE_CONFIG_CONTENT": json.dumps(OPENCODE_PERMS)}


UNSAFE_TOOLSETS = {"terminal", "file", "code_execution", "browser", "computer_use", "delegation", "cronjob",
                   "hermes-acp", "hermes-cli"}


def check_acp_tools(profile: str = ""):
    """Refuse to start Hermes unless its config.yaml limits ACP to safe toolsets (no terminal, files or code).

    The dashboard relies on `platform_toolsets.acp` in %LOCALAPPDATA%\\hermes\\config.yaml (or the profile's):
    without it Hermes' ACP default includes the terminal, which can get around edit approvals."""
    home = Path(os.path.expandvars(r"%LOCALAPPDATA%\hermes"))
    path = (home / "profiles" / profile if profile else home) / "config.yaml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise PermissionError(f"Can't read {path} to check Hermes' tools.")
    m = re.search(r"^platform_toolsets:\s*\n((?:[ \t]+.*\n?|\s*\n)*)", text, re.M)
    row = re.search(r"^[ \t]+acp:\s*\[([^\]]*)\]", m.group(1), re.M) if m else None
    sets = {x.strip().strip("'\"") for x in row.group(1).split(",")} if row else None
    if not sets or sets & UNSAFE_TOOLSETS:
        raise PermissionError(f"Hermes' ACP tools aren't restricted. Add `acp: [memory, session_search, skills, "
                              f"todo, web]` under platform_toolsets in {path}, then try again.")


def hermes_cli(cfg, *args: str, timeout: int = 60) -> str:
    """Run `hermes [-p profile] <args>` (session rename / delete) and return its output."""
    cmd, _ = command(cfg, "hermes")
    cmd = cmd[:-1] + list(args)  # drop the trailing "acp"
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, creationflags=flags)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or f"hermes exited {r.returncode}").strip()[-300:])
    return r.stdout


def mcp_servers() -> list[dict]:
    """The dashboard MCP server (agent/mcp_server.py), attached to every session."""
    return [{"name": "dashboard", "command": sys.executable, "args": ["-m", "agent.mcp_server"],
             "env": [{"name": "PYTHONPATH", "value": str(ROOT)}, {"name": "PYTHONIOENCODING", "value": "utf-8"}]}]


def instruction(mode: str, cwd: str, first: bool) -> str:
    """Text sent ahead of the message: the dashboard intro on a new session, then the mode's hint and skills."""
    m = MODES[mode]
    parts = [BASE] if first else []
    parts.append(m["hint"].format(cwd=cwd))
    if m.get("skills"):
        parts.append("Load these skills with your skills tool and follow them: " + ", ".join(m["skills"]) + ".")
    return "\n".join(parts)


def public() -> list[dict]:
    return [{"id": k, "label": v["label"], "tip": v["tip"], "agent": v["agent"]} for k, v in MODES.items()]
