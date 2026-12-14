"""The dashboard as an MCP server (stdio), so Hermes and OpenCode can read your dashboard data.

Run: python -m agent.mcp_server   (agents/sessions.py attaches it to every Hermes / OpenCode chat)

It exposes the read-only dashboard tools from chat/tools/dashboard.py (tasks, calendar, email, brief,
market, news, portfolio, search) plus add_task, alerts/reminders and paper trade ideas. Nothing here touches files, the shell or the network
beyond what those tools already do. Protocol: JSON-RPC 2.0, one message per line on stdin/stdout.
"""
import json
import sys

EXPOSED = ("get_time", "get_tasks", "get_calendar", "get_email", "get_brief", "get_market", "get_news",
           "get_portfolio", "search_dashboard", "add_task",
           # research desk (agent/chat/tools/invest.py): alerts you set in chat, paper trade ideas, events, filings...
           "add_alert", "add_reminder", "list_alerts", "delete_alert", "add_trade_idea", "get_trade_ideas", "discover_stocks",
           "get_events", "get_filings", "get_screens", "get_risk", "get_stock_news",
           # history layer, decision inbox, journal
           "search_history", "get_decisions", "get_journal")
ADMIN_ONLY = ("propose_dashboard_change",)  # only when DASH_MCP_ROLE=admin (set in the admin Hermes profile's mcp env)
PROTOCOL = "2025-06-18"


def _tools():
    import os
    from .chat.tools import REGISTRY
    names = EXPOSED + (ADMIN_ONLY if os.environ.get("DASH_MCP_ROLE") == "admin" else ())
    return {n: REGISTRY[n] for n in names if n in REGISTRY}


def _schema(tool) -> dict:
    """The tool's JSON schema without our private "optional" markers."""
    params = {k: {kk: vv for kk, vv in v.items() if kk != "optional"} for k, v in tool.params.items()}
    return {"name": tool.name, "description": tool.description,
            "inputSchema": {"type": "object", "properties": params,
                            "required": [k for k, v in tool.params.items() if not v.get("optional")]}}


def handle(msg: dict, tools: dict) -> dict | None:
    """One JSON-RPC message in, the reply out (None for notifications)."""
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None  # notifications/initialized and friends need no reply
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion") or PROTOCOL, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "dashboard", "version": "1"},
                  "instructions": "Vivaan's personal dashboard: his tasks, calendar, email, market quotes, "
                                  "portfolio, news and brief. Put a date on market or news info."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [_schema(t) for t in tools.values()]}
    elif method == "tools/call":
        tool = tools.get(params.get("name"))
        if not tool:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {params.get('name')}"}}
        from .chat.tools import Ctx
        from .config import load
        try:
            text, err = str(tool.fn(params.get("arguments") or {}, Ctx(cfg=load()))), False
        except Exception as e:
            text, err = f"error: {type(e).__name__}: {e}", True
        result = {"content": [{"type": "text", "text": text}], "isError": err}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    tools = _tools()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        reply = handle(msg, tools)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, default=str) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
