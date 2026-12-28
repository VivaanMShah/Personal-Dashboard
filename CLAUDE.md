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
- `dash agent on|off|status [model|bot|all]`: local model + Hermes gateway on/off (`agent/power.py`, `/api/power`, header button `components/shared/Power.jsx`); `--url`/`DASH_URL` runs it from another Tailscale device
- `dash autostart on|off|status`: server runs hidden from Windows login with a watchdog (logs in data/server.log)

## Layout
docs/DETAILS.md has the full repo map and how a request flows. One module per area, with its routes at the bottom of the same file. In short:
- `agent/server.py` builds the FastAPI app and mounts each module's `router`; `agent/loops.py` runs the background loops (refreshes, minute alerts tick, `_history_loop` 15 min, decisions 5 min + `journal.check()`, autopilot)
- `agent/sources.py` the data sources (`fetch_market`, `fetch_news`, `fetch_ical` (`[ical]` links: Canvas assignments become tasks, the rest events), `fetch_notion`, `calendar`, `gmail`), each returns a list of dicts; `agent/refresh.py` runs them in parallel, no LLM; `live_snapshot()` is what the page and the chat tools see
- `[you] name/about` fill `{name}`/`{about}` in every AI prompt via `config.personal()`; never hardcode a person in a prompt. Models: `llm.pick()` = local `find()` else `[cloud]` (only when enabled), then `[ai] claude_fallback`
- `agent/config.py` paths, config.toml + `.env` (fields of kind `secret` are saved in `.env` as `DASH_SECTION_KEY` and merged by `load()`; add new ones to `.env.example`), and the Settings page `#settings` (`components/settings/Settings.jsx`): add a field to `GROUPS` there and it shows up. Secrets are write-only; never add start_cmd/host/blocked_* there.
- Autopilot `agent/autopilot.py` (`[autopilot] enabled/mode`): default mode `quiet` = no model, no feed, card hidden: only `quiet_playbook()` (brief + one catch-up when you're back). Don't add unprompted AI output to it; he found that bloated. Ideas are written only on request. The rest of this line is `suggest`/`act`: event-driven, no clock jobs. Refreshes `poke()` it; `sense()` turns changes into salient events once each (deadline vs effort, moves vs the stock's own volatility, breaking news really about your symbols, real-person email, notes, decisions, earnings, you're back via PC idle time or a page visit, market bell), `playbook()` rules + one local-model call pick actions from a fixed list (insight, idea, add_task, research, draft_reply, notify, arrange, brief, refresh; daily caps, Undo, never trades or sends). It replaces the routines, 2:30am research, Sunday review and early due reminders (`owns()`), and `pace()` stretches/shrinks refresh intervals. Card `components/today/Agent.jsx`, Today order via `Board order=` (pref `agentLayout`). Today is `Board.jsx`: zones top/main/side (`WIDGETS` in prefs), cards as tall as their content, never scrolling inside.
- `agent/tasks.py` your own tasks (data/tasks.db) + `/api/tasks` (card `components/today/Tasks.jsx`, dates typed in words: `quickadd.js`); `agent/brief.py` the daily brief (`llm.small()`, small digest, skipped when nothing changed)
- `agent/email_filter.py` keeps only real-person, relevant mail: free header/sender rules first, then one cached local-model check for the few that pass. `snapshot.email` = kept, `email_hidden` = filtered with a reason. Sender rules in `data/email_rules.json` (`/api/email/rule`).
- `agent/breaking.py` breaking news (groups duplicate stories, score = model + rules in `score()`)
- `agent/assistant.py` Ideas card + ask box; `agent/markets.py` ticker lists (`data/market_lists.json`) and holdings
- `agent/heatmap.py` (+ `indicators.py`) market heatmap (`/api/heatmap`), UI in `web-next/components/heatmap/`
- `web-next/` the page (Next.js): `app/page.jsx` tabs; `app/globals.css` layout + `app/theme.css` look and phone (later rules win); `components/today|markets|chat|settings|shared|heatmap/`
- Chat tab: `web-next/components/chat/ChatTab.jsx` (chats saved to `data/chats/` via `/api/chats`, edit/regenerate/delete, tool cards with approvals, context meter, speed/GPU stats in `ModelStats.jsx`). Modes Chat/Research/Think run Hermes (`hermes acp`, default profile; its config.yaml limits `platform_toolsets.acp` to no terminal/file/code tools and `acp.check_acp_tools` refuses to start without that) and Code runs OpenCode (`opencode acp`, every edit/command asks) in a per-chat folder (default `C:\Github`). All in `agent/hermes/`: `acp.py` modes + skills + launch commands + the ACP client, `chat.py` chat <-> ACP session and event mapping (the page sends its edited `history`; a mismatch is fixed with `/undo N` plus a replay), `/api/agent/*` and `/api/chats`. Chats link to Hermes sessions (`agent_session`), so the list matches `hermes sessions list`: unopened Hermes sessions are listed from its state.db, ACP ones reopen with `session/load`, others are read via `hermes sessions export`; rename/delete mirror to Hermes. Every session gets the dashboard MCP server `agent/mcp_server.py` (all tools inline: read-only dashboard tools + `add_task`, alerts, paper ideas).
- Local LLM: Basalt only (`[basalt]` in config.toml), all in `agent/llm.py`: `find()` (`[llamacpp]`/`[strata]` only if those sections are added back), `LocalLLM` streaming client, `small()` small jobs (brief, ideas, email check, ask box, breaking scoring; `[ai] claude_fallback = false` means they're skipped, not sent to Claude, when Basalt is off), Start/Stop (`[basalt] start_cmd`, log in data/llama.log), and the digest of Basalt's /metrics + /v1/status for `/api/model/stats`.
- Alerts: `agent/alerts.py` (reminders, market moves, routines -> toast + ntfy; `push()` dedupes for other loops; alerts he sets in chat; signed one-click links)
- Research desk: `agent/invest/` (`market.py` tickers/quotes/events/filings/screens/discovery, `ideas.py` paper trade ideas + risk, `signals.py` signal lab + options thesis, `loop.py`, `api.py` routes), UI `web-next/components/markets/Desk.jsx` + `TradeIdeas.jsx`. Hermes jobs (overnight research, earnings notes, weekly review, study plan, email drafts) in `agent/hermes/jobs.py` -> `data/notes/`, shown in `components/today/Notes.jsx`. Settings `[invest]`. Ideas are paper only.
- Decisions/history/journal/self-edit: `agent/decisions.py` (inbox, `/api/decisions`, signed `/a/decide`), `agent/history.py` (data/history.db, FTS5, second brain; Ctrl+K `components/shared/Brain.jsx`), `agent/journal.py`, `agent/selfedit.py` (sandbox copy in data/selfedit, Apply/Reject only; never commits); their page routes are in `agent/workbench.py`. Signals run in `invest/loop.py` after the close. Research studio `agent/research.py` (`/api/research/context`, SSE `/api/research/brief`) + `components/markets/Studio.jsx`; Markets order: heatmap, studio, portfolio, journal, thesis/signals, feeds. Focus `agent/focus.py` (`/api/focus/start|stop`, holds alerts via `alerts.push`). The admin Hermes profile sets `DASH_MCP_ROLE: admin` on its dashboard MCP server to get `propose_dashboard_change`; the regular bot must not.
- Style: Ruff (`ruff format .`, `ruff check .`, config in `pyproject.toml`) and Prettier (`npm run format` in web-next). Tests: one file per area in `tests/`.

## Phone
- Installable home-screen app (manifest + icons in `web-next/public/`, phone CSS in `theme.css`). Discord (and Telegram) go through the Hermes gateway; `platform_toolsets.discord`/`.telegram` must stay free of terminal/file/browser. `[alerts] hermes_chat = "discord"` sends alerts via `hermes send` to one Discord channel per kind (`CHANNELS` in `agent/alerts.py`, override `[alerts.channels]`). The separate `admin` Hermes profile is the only Discord bot with terminal/file; keep its `approvals.mode: manual` and keep code_execution out of it.

## Robinhood holdings
- Portfolio card reads `data/holdings.json` (gitignored), priced live by yfinance.
- Settings > Portfolio > Connect Robinhood: `agent/robinhood.py` (OAuth to Robinhood's own MCP server, token in `secrets/robinhood_token.json`, sync every 30 min in `loops.py`). The token could trade, so `_Session.call` only allows `READ_TOOLS`: never add a tool that changes anything, and never give the token or module to Hermes, OpenCode or a model.
- Settings > Portfolio also imports a broker CSV (`markets.parse_csv`, `/api/holdings/import`): Robinhood's activity report or any positions export.
- "Sync my Robinhood holdings": read-only via the Robinhood connector (get_accounts → get_equity_positions for the default individual account, get_portfolio for cash), then rewrite that file: `{synced_at, source:"Robinhood", account:"Individual ••last4", cash, positions:[{symbol, shares, avg_cost}]}`. Never place trades.

## Notion
- `[notion]` in config.toml points at the "Tasks List" database. The dashboard can add tasks there and mark them Done (`/api/notion/...`).

Always put a date on market or news info you give him (e.g. "as of Nov 23, 2026").
