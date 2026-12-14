"""Everything that talks to a language model.

    local.py       which local model to use (Basalt; llama.cpp / Strata only if their config sections exist)
    client.py      LocalLLM: OpenAI-style streaming chat client with tool calls
    jobs.py        small() - one door for the small background jobs (brief, ideas, email check, ...)
    claude_cli.py  run() - the `claude -p` call, used only when Claude fallback is on or a tool asks for it
    process.py     Start/Stop the local model server from the page
    stats.py       a page-friendly digest of Basalt's /metrics + /v1/status
    text.py        helpers for reading model replies (first JSON list in a reply)
"""
