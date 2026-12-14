"""The Chat tab's agent: a local-model assistant with tools and tiered permissions.

    api.py      HTTP routes (/api/chat/...)
    loop.py     the agent loop: model -> tool calls -> policy -> approval -> results -> answer
    policy.py   auto / ask / blocked tiers, allowed folders, command blocklist
    tools/      the tools, one file per topic
    memory.py   remembered facts and notes (SQLite FTS5)
    rag.py      retrieval over the dashboard data for each message
    web.py      web search and page reader (public addresses only)
    desktop.py  Windows-MCP desktop control (Operator mode), via the tiny MCP client in mcp.py

Settings live in config.toml under [jarvis] (the agent's old name).
"""
