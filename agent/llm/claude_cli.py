"""The Claude Code CLI (`claude -p`), for the few places that may use Claude instead of the local model:
[ai] claude_fallback, the Ideas card's explicit Claude engine, and the chat's escalate_to_claude tool."""
import os
import shutil
import subprocess
from pathlib import Path

from ..config import DATA

DEFAULT_SYSTEM = "You write a short personal briefing. Plain text, no preamble, no markdown headers."


def find_exe():
    """Path to the claude CLI. Scheduled tasks may not see the user PATH, so also check the usual install spots."""
    exe = shutil.which("claude") or shutil.which("claude.cmd")
    if exe:
        return exe
    for c in (Path.home() / ".local/bin/claude.exe", Path.home() / "AppData/Roaming/npm/claude.cmd"):
        if c.exists():
            return str(c)
    raise RuntimeError("claude CLI not found on PATH")


def _clean_env():
    """Drop session vars inherited from a parent Claude app so the CLI uses its own login."""
    return {k: v for k, v in os.environ.items()
            if not (k.startswith("CLAUDE_CODE_") or k in ("CLAUDECODE", "ANTHROPIC_BASE_URL", "CLAUDE_PID"))}


def run(exe, model, prompt, system=DEFAULT_SYSTEM):
    """One prompt in, plain text out. No tools. Falls back to plain flags if this CLI version lacks one."""
    lean = [exe, "-p", "--model", model, "--output-format", "text", "--system-prompt", system, "--tools", ""]
    plain = [exe, "-p", "--model", model, "--output-format", "text"]
    last_err = ""
    for cmd in (lean, plain):
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                           timeout=180, cwd=str(DATA), env=_clean_env())
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
        last_err = (r.stderr or r.stdout).strip()[:300]
    raise RuntimeError(f"claude failed: {last_err}")
