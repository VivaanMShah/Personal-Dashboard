"""HTTP routes, one file per area of the page. server.py mounts every `router` here.

    dashboard.py  snapshot, refresh, email sender rules, breaking news, page prefs (/api/ui)
    tasks.py      your tasks, Notion tasks, one-click links from notifications (/a/done, /a/undo)
    markets.py    ticker lists, quote check, Robinhood holdings
    alerts.py     Alerts card: mutes, reminder times, test alert, run a routine
    ideas.py      Ideas card and the ask box
    setup.py      connect Carmen / Notion / Google from the page
    model.py      local model: start/stop, stats, direct chat
    chats.py      saved Chat tab conversations (data/chats/)
The chat agent's own routes are in agent/chat/api.py, the heatmap's in heatmap/api.py.
"""
