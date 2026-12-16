r"""The Chat tab's modes and which agent runs each one.

chat / research / think -> Hermes (`hermes acp`, your default profile, so chats show up in Hermes too; its
                           config.yaml sets platform_toolsets.acp to no terminal, file or code tools)
code                    -> OpenCode (`opencode acp`) in the chat's folder, asking before every edit, command or fetch

ACP can't preload Hermes skills, so a mode's skills are named in a short instruction sent with the first
message after the mode is picked. Optional overrides in config.toml:
    [agents]
    hermes = 'C:\...\hermes.exe'     opencode = 'C:\...\opencode.cmd'
    hermes_profile = ""  (default)     code_dir = 'C:\Github'
"""

import collections
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from ..config import ROOT

# ---- The Chat tab's modes and which agent runs each one.
BASE = (
    "You're the agent inside Vivaan's personal dashboard. The `dashboard` tools have his tasks, calendar, "
    "email, portfolio, market quotes, news and daily brief: use them instead of guessing. Put a date on any "
    "market or news info. Never place trades or move money. Keep answers short."
)

MODES = {
    "chat": {
        "label": "Chat",
        "agent": "hermes",
        "effort": "low",
        "tip": "Hermes: quick answers, dashboard data, web search",
        "hint": "Mode: Chat. Answer briefly and conversationally.",
    },
    "research": {
        "label": "Research",
        "agent": "hermes",
        "effort": "medium",
        "tip": "Hermes with research skills: searches, reads sources, cites them",
        "skills": ["arxiv", "grounded-citations", "blocked-page-recovery"],
        "hint": "Mode: Research. Search the web and read the sources before answering. Cite every claim "
        "with a link and say how recent each source is.",
    },
    "think": {
        "label": "Think",
        "agent": "hermes",
        "effort": "high",
        "tip": "Hermes reasoning hard: slower, for problems that need care",
        "hint": "Mode: Think. Work through the problem carefully step by step, check your reasoning, then "
        "give a clear answer.",
    },
    "code": {
        "label": "Code",
        "agent": "opencode",
        "opencode_mode": "build",
        "tip": "OpenCode in the chat's folder: reads and edits code (asks before every edit and command)",
        "hint": "Mode: Code. You're working in the folder {cwd}. Explain what you change.",
    },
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


UNSAFE_TOOLSETS = {
    "terminal",
    "file",
    "code_execution",
    "browser",
    "computer_use",
    "delegation",
    "cronjob",
    "hermes-acp",
    "hermes-cli",
}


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
        raise PermissionError(
            f"Hermes' ACP tools aren't restricted. Add `acp: [memory, session_search, skills, "
            f"todo, web]` under platform_toolsets in {path}, then try again."
        )


def hermes_cli(cfg, *args: str, timeout: int = 60) -> str:
    """Run `hermes [-p profile] <args>` (session rename / delete) and return its output."""
    cmd, _ = command(cfg, "hermes")
    cmd = cmd[:-1] + list(args)  # drop the trailing "acp"
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    r = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=flags
    )
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or f"hermes exited {r.returncode}").strip()[-300:])
    return r.stdout


def mcp_servers() -> list[dict]:
    """The dashboard MCP server (agent/mcp_server.py), attached to every session."""
    return [
        {
            "name": "dashboard",
            "command": sys.executable,
            "args": ["-m", "agent.mcp_server"],
            "env": [{"name": "PYTHONPATH", "value": str(ROOT)}, {"name": "PYTHONIOENCODING", "value": "utf-8"}],
        }
    ]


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


# ---- A small Agent Client Protocol (ACP) client: runs `hermes acp` / `opencode acp` and talks JSON-RPC over stdio.
def kill_tree(p):
    """Kill a process and everything it started."""
    if p.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.kill()


class ACPError(Exception):
    pass


class ACPClient:
    def __init__(
        self, cmd: list[str], env: dict | None = None, cwd: str | None = None, on_notify=None, on_request=None
    ):
        self.cmd, self.env, self.cwd = cmd, env, cwd
        self.on_notify = on_notify or (lambda method, params: None)
        self.on_request = on_request  # (method, params) -> result dict; raise to answer with an error
        self.proc: subprocess.Popen | None = None
        self._next = 0
        self._waiting: dict[int, list] = {}  # id -> [Event, reply]
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self.stderr = collections.deque(maxlen=40)  # last lines, for error messages

    # ---- lifecycle ----
    def start(self):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            self.cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.cwd,
            env={**os.environ, **(self.env or {})},
            creationflags=flags,
        )
        threading.Thread(target=self._read, daemon=True, name="acp-read").start()
        threading.Thread(target=self._drain, daemon=True, name="acp-err").start()
        return self

    @property
    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def close(self):
        if self.alive:
            kill_tree(self.proc)
        with self._lock:
            for slot in self._waiting.values():
                slot[1] = {"error": {"message": "agent closed"}}
                slot[0].set()

    # ---- JSON-RPC ----
    def _send(self, msg: dict):
        if not self.alive:
            raise ACPError("the agent process isn't running" + self._tail())
        data = (json.dumps(msg) + "\n").encode("utf-8")
        with self._write_lock:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()

    def request(self, method: str, params: dict, timeout: float | None = 120) -> dict:
        with self._lock:
            self._next += 1
            mid = self._next
            slot = self._waiting[mid] = [threading.Event(), None]
        try:
            self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
            if not slot[0].wait(timeout):
                raise ACPError(f"{method}: no answer after {timeout:.0f}s")
        finally:
            with self._lock:
                self._waiting.pop(mid, None)
        reply = slot[1] or {}
        if "error" in reply:
            err = reply["error"] or {}
            raise ACPError(f"{method}: {err.get('message') or err}" + (self._tail() if not self.alive else ""))
        return reply.get("result") or {}

    def notify(self, method: str, params: dict):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _tail(self) -> str:
        last = [l for l in self.stderr if l.strip()][-3:]
        return (" (" + " | ".join(last)[-300:] + ")") if last else ""

    def _read(self):
        for raw in self.proc.stdout:
            try:
                msg = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue  # agents sometimes print banners on stdout
            if not isinstance(msg, dict):
                continue
            method, mid = msg.get("method"), msg.get("id")
            if method is None and mid is not None:
                with self._lock:
                    slot = self._waiting.get(mid)
                if slot:
                    slot[1] = msg
                    slot[0].set()
            elif method and mid is not None:
                threading.Thread(target=self._answer, args=(mid, method, msg.get("params") or {}), daemon=True).start()
            elif method:
                try:
                    self.on_notify(method, msg.get("params") or {})
                except Exception:
                    pass
        self.close()

    def _answer(self, mid, method, params):
        try:
            if not self.on_request:
                raise ACPError(f"{method} is not supported")
            reply = {"jsonrpc": "2.0", "id": mid, "result": self.on_request(method, params)}
        except Exception as e:
            reply = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": str(e)[:200]}}
        try:
            self._send(reply)
        except Exception:
            pass

    def _drain(self):
        for raw in self.proc.stderr:
            self.stderr.append(raw.decode("utf-8", "replace").rstrip())
