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
- `dash brief` · `dash chat stop|log`
- `dash agent on|off|status [model|bot|all]`: local model + Hermes gateway on/off (`agent/power.py`, `/api/power`, header button `components/shared/Power.jsx`); `--url`/`DASH_URL` runs it from another Tailscale device
- `dash autostart on|off|status`: server runs hidden from Windows login with a watchdog (logs in data/server.log)

## Layout
README.md has the full repo map and how a request flows. In short:
- `agent/sources/*` one file per source, each returns a list of dicts
- `agent/refresh.py` runs all sources in parallel, no LLM; `live_snapshot()` is what the page and the chat tools see
- `agent/background.py` refresh loops + minute alerts tick; `agent/server.py` builds the FastAPI app and mounts the routers
- Autopilot `agent/autopilot.py` (`[autopilot] enabled/mode`): event-driven, no clock jobs. Refreshes `poke()` it; `sense()` turns changes into salient events once each (deadline vs effort, moves vs the stock's own volatility, breaking news really about your symbols, real-person email, notes, decisions, earnings, you're back via PC idle time or a page visit, market bell), `playbook()` rules + one local-model call pick actions from a fixed list (insight, idea, add_task, research, draft_reply, notify, arrange, brief, refresh; daily caps, Undo, never trades or sends). It replaces the routines, 2:30am research, Sunday review and early due reminders (`owns()`), and `pace()` stretches/shrinks refresh intervals. Routes `agent/routes/autopilot.py`, card `components/today/Agent.jsx`, Today order via `Board order=` (pref `agentLayout`).
- `agent/routes/*` HTTP routes, one file per area (dashboard, tasks, markets, alerts, ideas, setup, model, chats)
- `agent/brief.py` the daily brief (local model via `agent/llm/jobs.py`, small digest, skipped when nothing changed)
- `agent/email_filter.py` keeps only real-person, relevant mail: free header/sender rules first, then one cached local-model check for the few that pass. `snapshot.email` = kept, `email_hidden` = filtered with a reason. Sender rules in `data/email_rules.json` (`/api/email/rule`).
- `agent/breaking.py` breaking news (groups duplicate stories, score = model + rules in `score()`)
- `agent/assistant.py` Ideas card + ask box; `agent/holdings.py`, `agent/market_lists.py` portfolio and ticker lists
- `heatmap/` market heatmap backend (`/api/heatmap`), UI in `web-next/components/heatmap/`; lists in `data/market_lists.json`
- `web-next/` the page (Next.js): `app/page.jsx` tabs; `components/today|markets|chat|log|shared|heatmap/`
- Chat tab: `web-next/components/chat/ChatTab.jsx` (chats saved to `data/chats/` via `/api/chats`, edit/regenerate/delete, tool cards with approvals, context meter, speed/GPU stats in `ModelStats.jsx`). Modes Chat/Research/Think run Hermes (`hermes acp`, default profile; its config.yaml limits `platform_toolsets.acp` to no terminal/file/code tools and `modes.check_acp_tools` refuses to start without that) and Code runs OpenCode (`opencode acp`, every edit/command asks) in a per-chat folder (default `C:\Github`). All in `agent/agents/`: `acp.py` ACP client, `modes.py` modes + skills + launch commands, `sessions.py` chat <-> ACP session and event mapping (the page sends its edited `history`; a mismatch is fixed with `/undo N` plus a replay), `api.py` (`/api/agent/*`). Chats link to Hermes sessions (`agent_session`), so the list matches `hermes sessions list`: unopened Hermes sessions are listed from its state.db, ACP ones reopen with `session/load`, others are read via `hermes sessions export`; rename/delete mirror to Hermes. Every session gets the dashboard MCP server `agent/mcp_server.py` (read-only dashboard tools from `agent/chat/tools/dashboard.py` + `add_task`).
- Old built-in agent: `agent/chat/` (`/api/chat/*`, `/api/jarvis/*`, settings `[jarvis]`) still runs but the page no longer uses it.
- Local LLM: Basalt only (`[basalt]` in config.toml), all in `agent/llm/`: `local.py` finds it (`[llamacpp]`/`[strata]` only if those sections are added back), `client.py` streaming client, `jobs.py` small jobs (brief, ideas, email check, ask box, breaking scoring; `[ai] claude_fallback = false` means they're skipped, not sent to Claude, when Basalt is off), `process.py` Start/Stop (`[basalt] start_cmd`, log in data/llama.log), `stats.py` digests Basalt's /metrics + /v1/status for `/api/model/stats` (`agent/routes/model.py`).
- Alerts: `agent/alerts/routines.py` (reminders, market moves, routines -> toast + ntfy; `push()` dedupes for other loops), `agent/alerts/custom.py` (alerts he sets in chat), `agent/alerts/links.py` (signed one-click links)
- Settings page `#settings` (header sliders button > Settings): `components/settings/Settings.jsx`, fields + checks in `agent/settings.py` (add a field there and it shows up), routes in `agent/routes/setup.py`. Secrets are write-only; never add start_cmd/host/blocked_* there.
- Research desk: `agent/invest/` (tickers, quotes, events, filings, screens, risk, ideas = paper trade ideas, loop), routes in `agent/routes/invest.py`, UI `web-next/components/markets/Desk.jsx` + `TradeIdeas.jsx`. Hermes jobs (overnight research, earnings notes, weekly review, study plan, email drafts) in `agent/agents/jobs.py` -> `data/notes/`, shown in `components/today/Notes.jsx`. Settings `[invest]`. Ideas are paper only.
- Decisions/history/journal/self-edit: `agent/decisions.py` (inbox, `/api/decisions`, signed `/a/decide`), `agent/history.py` + `agent/brain.py` (data/history.db, FTS5; Ctrl+K `components/shared/Brain.jsx`), `agent/journal.py`, `agent/invest/options.py` + `signals.py`, `agent/selfedit.py` (sandbox copy in data/selfedit, Apply/Reject only; never commits). Routes in `agent/routes/{history,decisions,workbench}.py`. Loops in `background.py` (`_history_loop` 15 min, `_decisions_loop` 5 min + `journal.check()`); signals run in `invest/loop.py` after the close. Research studio `agent/research.py` (`/api/research/context`, SSE `/api/research/brief`) + `components/markets/Studio.jsx`; Markets order: heatmap, studio, portfolio, journal, thesis/signals, feeds. Focus `agent/focus.py` (`/api/focus/start|stop`, holds alerts via `routines.push`). Theme refinements in `web-next/app/refine.css` (loaded last). The admin Hermes profile sets `DASH_MCP_ROLE: admin` on its dashboard MCP server to get `propose_dashboard_change`; the regular bot must not.

## Phone
- Installable home-screen app (manifest + icons in `web-next/public/`, phone CSS at the end of `brutal.css`). Discord (and Telegram) go through the Hermes gateway; `platform_toolsets.discord`/`.telegram` must stay free of terminal/file/browser. `[alerts] hermes_chat = "discord"` sends alerts via `hermes send` to one Discord channel per kind (`CHANNELS` in `agent/alerts/routines.py`, override `[alerts.channels]`). The separate `admin` Hermes profile is the only Discord bot with terminal/file; keep its `approvals.mode: manual` and keep code_execution out of it.

## Robinhood holdings
- Portfolio card reads `data/holdings.json` (gitignored), priced live by yfinance.
- "Sync my Robinhood holdings": read-only via the Robinhood connector (get_accounts → get_equity_positions for the default individual account, get_portfolio for cash), then rewrite that file: `{synced_at, source:"Robinhood", account:"Individual ••last4", cash, positions:[{symbol, shares, avg_cost}]}`. Never place trades.

## Notion
- `[notion]` in config.toml points at the "Tasks List" database. The dashboard can add tasks there and mark them Done (`/api/notion/...`).

Always put a date on market or news info you give him (e.g. "as of Nov 23, 2026").
