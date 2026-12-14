"""Permission tiers for the chat agent's tools (config section [jarvis]).

    auto     runs without asking
    ask      needs Approve/Deny in the UI
    blocked  never runs, even if approved

Paths are checked AFTER expanding ~, %VARS%/$env:VARS, `..` and symlinks/junctions (Path.resolve),
so tricks like `~/Documents/../.ssh` or a junction inside an allowed folder can't reach a blocked spot.
"""
import os
import re
from dataclasses import dataclass
from pathlib import Path

from ..config import ROOT

AUTO, ASK, BLOCKED = "auto", "ask", "blocked"


@dataclass
class Decision:
    tier: str
    reason: str = ""


def expand(p: str) -> Path:
    """~ , %VAR%, $env:VAR, $VAR, then resolve .. and junctions/symlinks."""
    s = str(p).strip().strip('"').strip("'")
    s = re.sub(r"\$env:(\w+)", lambda m: os.environ.get(m.group(1), m.group(0)), s, flags=re.I)
    s = os.path.expandvars(os.path.expanduser(s))
    path = Path(s)
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve(strict=False)


def _norm(p: Path) -> str:
    return os.path.normcase(str(p)).rstrip("\\/")


def inside(path: Path, folder: Path) -> bool:
    a, b = _norm(path), _norm(folder)
    return a == b or a.startswith(b + os.sep)


class Policy:
    def __init__(self, cfg: dict):
        j = cfg.get("jarvis", {})
        self.allowed = [expand(f) for f in j.get("allowed_folders", [])]
        self.blocked = [expand(f) for f in j.get("blocked_paths", [])] + [expand(str(ROOT / "secrets"))]
        self.patterns = [re.compile(r, re.I) for r in j.get("blocked_commands", [])]

    # ---- paths ----
    def is_blocked_path(self, p) -> bool:
        path = expand(p)
        return any(inside(path, b) for b in self.blocked)

    def is_allowed_path(self, p) -> bool:
        path = expand(p)
        return any(inside(path, a) for a in self.allowed) and not self.is_blocked_path(p)

    # ---- commands ----
    def check_command(self, cmd: str) -> Decision:
        for pat in self.patterns:
            if pat.search(cmd):
                return Decision(BLOCKED, f"matches blocked pattern {pat.pattern!r}")
        # any blocked path mentioned in the command (after expanding env vars / ~)
        for tok in _path_tokens(cmd):
            if self.is_blocked_path(tok):
                return Decision(BLOCKED, f"touches blocked path {tok}")
        # recursive delete only inside allowed folders
        if re.search(r"\b(Remove-Item|rm|rmdir|rd|del|ri)\b", cmd, re.I) and re.search(r"-r(ecurse)?\b|/s\b", cmd, re.I):
            targets = [t for t in _path_tokens(cmd)] or ["."]
            for t in targets:
                if not self.is_allowed_path(t):
                    return Decision(BLOCKED, f"recursive delete outside allowed folders: {t}")
        return Decision(ASK)

    # ---- main entry ----
    def decide(self, tool, args: dict) -> Decision:
        """tool: a tools.Tool. Returns the effective tier for this call."""
        for key in tool.path_args:
            if key in args and args[key]:
                if self.is_blocked_path(args[key]):
                    return Decision(BLOCKED, f"{args[key]} is a blocked path")
                if not self.is_allowed_path(args[key]):
                    return Decision(BLOCKED, f"{args[key]} is outside allowed folders")
        keys = tool.command_arg if isinstance(tool.command_arg, (tuple, list)) else (tool.command_arg,)
        text = " ".join(str(args[k]) for k in keys if k and args.get(k))
        if text:
            d = self.check_command(text)
            if d.tier == BLOCKED:
                return d
        return Decision(tool.tier)


_TOKEN = re.compile(r"""("[^"]+"|'[^']+'|[^\s;|,()]+)""")


def _path_tokens(cmd: str):
    """Pieces of a command that look like paths."""
    out = []
    for t in _TOKEN.findall(cmd):
        t = t.strip("'\"")
        if t.startswith("-") and not re.match(r"-\w+:", t):
            continue
        if re.match(r"^-\w+:(.+)", t):  # -Path:C:\x
            t = t.split(":", 1)[1]
        if re.search(r"[\\/~%]|^\.\.?$|^[a-z]:", t, re.I) or t.lower().startswith("$env:"):
            out.append(t)
    return out
