# Personal dashboard agent

This folder is Vivaan's personal dashboard. When he runs `claude` here, act as his personal agent.

## Keep it cheap on tokens
- Current state is already collected in `data/snapshot.json`. Read that file. Do NOT re-fetch news, email or market data yourself and do NOT web search unless he asks for something the snapshot doesn't have.
- Read only the keys you need (e.g. `tasks`, `brief`). Don't dump the whole file back to him.
- Need fresh data? Run `dash refresh` and read the snapshot again.
- Short answers. No recaps.

## Commands
- `dash refresh` / `dash refresh --brief`
- `dash add "title" --due 2026-11-25T23:59` · `dash tasks` · `dash done <id>`
- `dash brief`

## Layout
- `agent/sources/*` one file per source, each returns a list of dicts
- `agent/refresh.py` runs all sources in parallel, no LLM
- `agent/brief.py` the only LLM call (`claude -p`, Haiku, small digest, skipped when nothing changed)
- `agent/server.py` FastAPI + hourly loop, `web/index.html` the page
- Strata (local LLM) goes through `/api/strata/chat`, url in `config.toml [strata]`

Always put a date on market or news info you give him (e.g. "as of Nov 23, 2026").
