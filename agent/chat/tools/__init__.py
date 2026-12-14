"""Tools the chat agent can call, one file per topic. Importing this package registers them all in REGISTRY.

    base.py       Tool, Ctx, REGISTRY, @tool, run_proc / kill_tree
    dashboard.py  tasks, brief, market, news, email, calendar, portfolio, search_dashboard
    invest.py     alerts/reminders you set, trade ideas, events, filings, screens, risk, news about your stocks
    internet.py   web_search, news_search, read_webpage
    files.py      list_dir, read_file, write_file (allowed folders only)
    pc.py         PowerShell, apps, URLs, clipboard, notify, escalate_to_claude
    memory.py     remember, recall, forget

Tool options (see @tool in base.py):
    tier        "auto" | "ask"            (policy can still escalate a call to "blocked")
    path_args   arg names holding paths   (checked against allowed/blocked folders)
    command_arg arg name holding a shell command (checked against the command blocklist)
    external    True if the result is outside text (email, news, files, web): it taints the turn
"""
from .base import REGISTRY, Ctx, S, Tool, kill_tree, ps, run_proc, tool  # noqa: F401
from . import dashboard, invest, internet, files, pc, memory  # noqa: E402,F401  (registration order = order the model sees)
