# How dash works

The long version of the [README](../README.md): repo map, setup and notes on each feature.

One page with your tasks (Canvas, Notion, plus your own), calendars, Gmail, market numbers and a heatmap, market/world headlines, a short daily brief, and a Chat tab backed by your local model (Basalt). Runs on the Windows PC, you open it from the laptop over SSH.

## How it saves tokens
- Python pulls all the data. No LLM involved.
- Every AI job (brief, ideas, email check, breaking-news scoring, ask box) runs on your local model through `llm.small()` in `agent/llm.py`. With `[ai] claude_fallback = false` (the default) nothing goes to Claude: when the model is off the job is skipped and the last result stays up.
- The brief sees a ~1.5k token digest (titles only), and is skipped when nothing changed, during quiet hours (1–7am), and if the last one is under 2 hours old.
- `Refresh + brief` / `dash refresh --brief` forces a new one.
- Running `claude` in this folder reads `data/snapshot.json` instead of re-fetching (see CLAUDE.md).

## Repo map
```
dash.py / dash.cmd       the `dash` command (serve, refresh, add, tasks, done, brief, agent, autostart, auth)
agent/                   the backend (Python, FastAPI). Each area is one file and keeps its routes at the bottom.
  server.py              builds the app, mounts the routes, serves the page
  loops.py               background loops: refreshes, the minute alerts tick, history, decisions, autopilot
  config.py              paths, config.toml, and the Settings page
  refresh.py             runs every source in parallel -> data/snapshot.json; live_snapshot() for the page
  sources.py             the data sources: Yahoo quotes, RSS news, iCal links, Notion, Google Calendar + Gmail
  tasks.py               your own tasks (data/tasks.db)
  brief.py               the daily brief
  breaking.py            breaking news: Reddit / Google News, model scoring, duplicates grouped
  email_filter.py        keeps real-person mail: header rules, then one cached model check
  assistant.py           Ideas card + ask box (safe actions on your own task list)
  alerts.py              reminders, market moves, routines -> toast / ntfy / Discord; alerts you set; one-click links
  autopilot.py           quiet by default: a fresh brief when you come back. suggest / act modes also use the model
  decisions.py           decision inbox: what needs your call, one-tap safe actions
  history.py             everything seen, in data/history.db (SQLite + FTS5), and the Ctrl+K second brain
  markets.py             your ticker lists and holdings
  robinhood.py           Robinhood sign-in and read-only sync of positions and cash
  heatmap.py             market heatmap tiles and price history (+ indicators.py for the math)
  research.py            research studio: everything about a ticker or topic, plus a streamed local-model note
  journal.py             investing journal: a thesis per holding, checked against news, scored vs the S&P 500
  focus.py               focus sessions that act on the PC (silence toasts, minimize, hold alerts), undone after
  selfedit.py            self-editing dashboard: OpenCode builds a change in a sandbox copy, you Apply or Reject
  workbench.py           routes for journal, self-edit, focus, options thesis, signal lab, research studio
  power.py               agent on/off: Basalt and the Hermes gateway
  llm.py                 the local model: finding it, the chat client, small jobs, Start/Stop, speed stats
  mcp_server.py          the dashboard as an MCP server for Hermes and OpenCode
  hermes/                the Chat tab's agents over ACP: acp.py (modes + client), chat.py (sessions, routes,
                         saved chats), jobs.py (headless Hermes notes)
  invest/                research desk: market.py (tickers, quotes, events, filings, screens, discovery),
                         ideas.py (paper trade ideas, risk), signals.py (signal lab, options thesis), loop.py, api.py
web-next/                the page (Next.js static export -> web-next/out)
  app/                   page.jsx (tabs), layout.jsx, globals.css (layout), theme.css (look + phone)
  components/today/      Today tab: board, Now + focus, decisions, brief, tasks + timeline, ideas, email, news, alerts, notes
  components/markets/    Markets tab: heatmap, studio, portfolio, lists, journal, thesis, signals, research desk
  components/heatmap/    heatmap, stock panel + chart, helpers (lib.js)
  components/chat/       Chat tab: ChatTab, messages, model stats
  components/settings/   Settings page
  components/shared/     api helpers + jobs, prefs, phone helpers (ui.jsx), Customize, Brain (Ctrl+K), Markdown, Power
tests/                   pytest suite, one file per area (fake model, no network)
data/                    runtime state (snapshot, tasks.db, logs, chats); not in git
.env                     keys and private links (template: .env.example); not in git
secrets/                 Google token (never share); not in git
```

**How a request flows:** the page calls `/api/...` → the route at the bottom of that area's module (for example `/api/tasks` in
`agent/tasks.py`) → it reads `data/snapshot.json` through `refresh.live_snapshot()` (kept fresh by `loops.py`) or calls a helper in
the same module. A chat message goes `ChatTab.jsx` → `POST /api/agent/chat` → `agent/hermes/chat.py` → Hermes or OpenCode (an ACP
process that calls Basalt and the dashboard MCP server) → events streamed back as SSE.

**Code style:** Python is formatted and linted with Ruff (`ruff format .` and `ruff check .`, settings in `pyproject.toml`), the page
with Prettier (`npm run format` in web-next).

## Setup (on the PC)
Needs Python 3.11+ and Node.js. Claude Code is only needed for the optional `[ai] claude_fallback`.

```powershell
cd C:\path\to\dash
npm --prefix web-next install
npm --prefix web-next run build
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```
The npm lines build the page. The script creates the venv, makes `config.toml`, adds `dash` to PATH and starts the server at logon (hidden, restarts on crash). Then open Settings on the page and fill in what you use:

**Calendars** (easiest, no sign-in): paste iCal links in Settings > Calendars.
- Canvas: Calendar → Calendar Feed. Assignments go to To do, Canvas events to the calendar.
- Google Calendar: Settings → your calendar → *Secret address in iCal format*. Unlike the Google sign-in below, it doesn't expire.
- iCloud: share the calendar as public and copy its link. Subscribed calendars can't be shared, so paste Canvas directly.

These links are passwords: anyone who has one can read that calendar.

**Google Calendar + Gmail** (read-only):
1. console.cloud.google.com → new project → enable *Google Calendar API* and *Gmail API*.
2. OAuth consent screen → External → add yourself as a test user.
3. Credentials → Create OAuth client ID → *Desktop app* → download JSON → save as `secrets\google_credentials.json`.
4. On the PC itself (not over SSH, it opens a browser): `dash auth google`.

**Notion**: notion.so/my-integrations → new integration → copy secret → paste it in Settings > Notion. Open your tasks database → ••• → Connections → add the integration. Copy the database ID from its URL. Set the property names if yours aren't `Name` / `Due` / `Status`.

**Markets**: edit `watchlist` in config.

Restart after editing config: `Restart-ScheduledTask`, or just `Stop-ScheduledTask VivaanDashboard; Start-ScheduledTask VivaanDashboard`.

## Settings page
Header > sliders button > **Settings** (or open `/#settings`). Everything someone else needs to make the dashboard theirs:
- **About you**: your name and a line about you. The AI prompts (brief, news picks, email check, autopilot, Hermes) use these.
- **Models**: your local model's address (any OpenAI-style server: Basalt, llama.cpp, LM Studio, Ollama) and key, an optional
  cloud model (OpenAI, OpenRouter, Groq...) used only while the local one is off, and the Claude Code fallback. **Test** says
  which one the dashboard would use. The Hermes bots use their own model setting in Hermes' `config.yaml`.
- **Calendars, Notion, Google, Reddit and news, Alerts, Agent**: paste the details, Save, then Test.
- **Portfolio**: **Connect Robinhood** (sign in on the PC; positions and cash then sync every 30 minutes, `agent/robinhood.py`, reading
  only, token in `secrets/`), or upload a broker CSV, check what it found, then replace your positions. Robinhood's activity report
  (Account > Reports and statements > Reports) is replayed into shares and average cost; other brokers' positions exports work too.

Keys and private links are saved in `.env`, everything else in `config.toml`, and positions in `data/holdings.json`. Git
ignores all of them, and `tests/test_config.py` checks that it does. Saved secrets are never shown again. To fill `.env` in by
hand, copy `.env.example`. Keys left in an older `config.toml` move to `.env` when the server starts.

## Use it from the laptop
The server only listens on 127.0.0.1, so nothing is exposed. Tunnel it:

```powershell
ssh -N -L 8787:127.0.0.1:8787 you@your-pc
```
(`your-pc` = Tailscale name, or the PC's IP.) Then open http://localhost:8787 on the laptop.

Or skip the tunnel: `tailscale serve --bg --set-path /hermes 8787` on the PC publishes it to your own Tailscale devices at
`https://<pc>.<tailnet>.ts.net/hermes` (never use `tailscale funnel`, that's the public internet; the page has no login).

**Turn the agent on/off from anywhere:** the power button in the header, or on any computer with Python and this repo:
```powershell
$env:DASH_URL = "https://<pc>.<tailnet>.ts.net/hermes"
python dash.py agent on        # model + Hermes bots; also: off, status, `on bot`, `off model`
```
The dashboard server stays up when the agent is off, so you can always turn it back on. The PC has to be awake.

Commands over SSH:
```
ssh you@your-pc dash refresh          # refresh now
ssh you@your-pc dash refresh --brief  # refresh + new brief
ssh you@your-pc dash add "Study for 4181H midterm" --due 2026-12-01T09:00
ssh you@your-pc dash brief
```

## Local model (Basalt)
`[basalt] url` in config.toml points at Basalt (OpenAI-style `/v1/chat/completions`). Every local-model call goes through `find()` in `agent/llm.py`; the page talks to it through the dashboard server, so the laptop needs only one tunnel. The Chat tab's **Start** button runs `[basalt] start_cmd` (log in `data/llama.log`). `[llamacpp]` / `[strata]` sections still work if you add them back (see config.example.toml).

## Chat tab (Hermes + OpenCode)
Open the **Chat** tab (phone: bottom bar) and pick a mode in the header. Code: `agent/hermes/`. Both agents run on Basalt and talk to the dashboard over ACP (`hermes acp`, `opencode acp`); one agent process per open chat (at most 3, idle ones close after 30 min).

| Mode | Agent | What it does |
|---|---|---|
| **Chat** | Hermes, low reasoning | quick answers, dashboard data, web search |
| **Code** | OpenCode, build mode | works in the folder box in the header (default `C:\Github`, remembered per chat) |
| **Research** | Hermes, medium reasoning | told to load the `arxiv`, `grounded-citations` and `blocked-page-recovery` skills; cites sources |
| **Think** | Hermes, high reasoning | slower, careful answers |

Modes and their skills are in `agent/hermes/acp.py` (ACP can't preload skills, so the mode's instruction names them with the first message after you switch).

**Safety**
- Hermes runs as `hermes acp` on your default profile. `%LOCALAPPDATA%\hermes\config.yaml` (backup `config.yaml.bak-before-dashboard-acp`) sets `platform_toolsets.acp: [memory, session_search, skills, todo, web]`, so ACP gets no terminal, file or code tools (CLI, Discord and WhatsApp are unchanged). The dashboard checks that line before starting Hermes and refuses if it's missing or lists terminal/file/code tools (`acp.check_acp_tools`). Edits ask (`edit_approval_policy = ask`). The older `dashboard` profile is no longer used.
- OpenCode is started with `OPENCODE_CONFIG_CONTENT` setting `edit`, `bash`, `webfetch` and `external_directory` to `ask`: every edit and command shows Approve / Deny / Always this chat.
- The dashboard asks nothing else of the agents: file and terminal requests from them are refused.

**Same chats as Hermes**: each Hermes chat here is a Hermes session (`agent_session` on the chat), so it shows in `hermes sessions list` with the title Hermes gives it. The chat list also shows Hermes sessions not opened here yet (read from Hermes' `state.db`, read-only). Clicking one started over ACP reopens it (`session/load`) and continues it in place. One from the CLI, Discord or WhatsApp is read with `hermes sessions export` and continues in a new Hermes session, since Hermes' ACP can only reopen ACP sessions. Edit / Regenerate / Delete-a-message send `/undo N` so Hermes drops the same turns. Renaming a chat renames the Hermes session, and deleting one deletes it in Hermes too (after a confirm).

**Dashboard data**: every session gets the `dashboard` MCP server (`python -m agent.mcp_server`): read tools for tasks, calendar, email, brief, market, news, portfolio, history, decisions, journal and the research desk, plus `add_task`, alerts and paper trade ideas. `propose_dashboard_change` is only for the admin profile.

Optional overrides in config.toml: `[agents] hermes`, `opencode` (paths), `hermes_profile`, `code_dir`.

**Tests**: `.venv\Scripts\python -m pytest -q` (fake model, no network).

## Web app (Next.js)
`web-next/` is the UI. `npm run build` there writes `web-next/out`, which the Python server serves at `/`. For live editing: `npm run dev` (port 3000, proxies `/api` to 8787).

**Phone**: `tailscale serve --bg 8787` serves it over HTTPS to your tailnet only (server stays on 127.0.0.1). Open `https://<this-pc>.<tailnet>.ts.net` on the phone → Share → Add to Home Screen.

## How much the AI does on its own
Settings > Agent > "Autopilot may":
- **quiet** (default): rewrites the brief when you come back to the PC, and sends one catch-up after 6+ hours away. The Autopilot
  card is hidden and the cards stay where you put them.
- **suggest**: also proposes ideas you accept or dismiss.
- **act**: also adds tasks, researches stocks and drafts replies by itself. All undoable; it never sends or trades.

Always on: the brief, the email check, breaking-news scoring, and judging news against your journal. Ideas are only written when
you press **Get ideas**.

## Routines and alerts
A background loop runs every minute (`agent/alerts.py`). It never calls Claude.
- **Routines** (`[[routines]]` in config.toml): morning brief at 8:00, market open recap at 9:35, market close recap at 16:05, weekdays only. Each one is built from the snapshot. If the local model is running, it rewrites it into a short note; if not, you get the plain facts. A routine runs once a day and only within 30 minutes of its time, so it won't send a stale one after a reboot. Market routines refresh the data first.
- **Alerts:** a task due within 24h, a watchlist stock moving ±3% or more, a calendar event within 15 min. Each alert is sent once, with the date and time stamped on it.
- **Delivery:** a Windows toast, plus a phone push when `[alerts] ntfy_topic` is set. Install the ntfy app and subscribe to that topic. Use a long random topic name, because anyone who knows it can read your alerts.
- **Alerts card** on the Today tab: a mute toggle for each alert kind, ▶ to run a routine now, Test to send a test alert, and recent alert history. State is kept in `data/alerts.json`.

## Phone: home-screen app + Discord
- **Home-screen app:** open the Tailscale URL on your phone → Share → **Add to Home Screen** (Android: menu → Install app). It opens full screen as "Dash". Home-screen apps have no reload button: use Customize → **Reload app** after a rebuild. Icons come from `web-next/scripts/icons.mjs` (`node scripts/icons.mjs`).
- **Discord (Hermes gateway):** the bot token and allowed users live in Hermes' `.env` (`hermes gateway setup` → Discord); the gateway runs as the `Hermes_Gateway` scheduled task. Hermes' `config.yaml` limits Discord and Telegram to `[memory, session_search, skills, todo, web, dashboard]` (no terminal, files, browser or cron from a chat; `dashboard` is `agent/mcp_server.py` under `mcp_servers`). Backups: `config.yaml.bak-before-discord`, `config.yaml.bak-before-telegram`.
- **Admin bot (Hermes profile `admin`):** a second Discord bot with terminal + file tools for one private channel. `approvals.mode: manual`, so every command Hermes flags waits for an Approve/Deny button (nothing runs after 5 min). No code_execution/cron/browser/computer_use. Set up with `hermes -p admin gateway setup` -> Discord, then `hermes gateway restart`.
- **Alerts to Discord:** `[alerts] hermes_chat = "discord"` sends every alert through the main (safe) bot with `hermes send`, one channel per kind: #brief (morning brief with the full written brief, market open/close, agent notes), #tasks (deadlines, calendar), #markets (moves, holdings news, earnings, filings, screens, paper ideas, risk), #news (breaking), #alerts (alerts you set). Override in `[alerts.channels]`; a missing channel falls back to the bot's home channel (`/sethome`). Deadline alerts carry a signed Mark done link on `[server] public_url` (Tailscale); `/a/done` ignores link-preview bots.

## Research desk (Markets tab)
`agent/invest/loop.py` runs each check on its own clock; results land in `data/*.json` and on the desk. No trades, ever.
- **Your stocks in the news:** breaking stories are tagged with your holdings/watchlist tickers (`invest/market.py`). A confirmed, high-scoring story about a stock you hold sends a "Your stocks" alert, and the model says how it could affect the holding.
- **Coming up:** earnings and ex-dividend dates (Yahoo, every 12h), FOMC decisions (federalreserve.gov) and your `[invest] macro` dates. Alerts the evening before a holding reports and the morning of a Fed decision.
- **Unusual moves:** volume 2x+, 52-week highs/lows, 3%+ gaps, RSI extremes, checked during market hours. Strong signals on holdings alert.
- **SEC filings:** 8-K (with plain-English item names), 10-Q/K, insider Form 4s ("CFO sold 10,000 sh at $150"), 13D/G. Needs `[invest] sec_user_agent`.
- **Portfolio check:** concentration, sector weight, correlated pairs, drawdown from the 6-month peak, a bad day. Warnings alert once a day.
- **Trade ideas:** yours or Hermes', tracked on paper: entry trigger, stop, target, review date; alerts when one fires; a scorecard (win rate, average, by source). **Ask Hermes** queues an ideas job that calls `add_trade_idea`.
- **Your alerts** (Alerts card): ask Hermes "tell me if NVDA drops 5%" or "remind me Friday 6pm". Tools `add_alert`/`add_reminder` in the dashboard MCP server; each fires once.
- **Agent notes** (Today card, `agent/hermes/jobs.py`): headless Hermes runs that write a Markdown note: overnight research, earnings preview/recap, weekly review, study plan, or a research request. Any tool permission it asks for is denied. **Draft reply** on an email asks Hermes for a reply you copy or open in your mail app; it never sends.

## Decisions, history, Now, journal, signals, self-edit
- **Decision inbox** (Today card, `agent/decisions.py`, every 5 min): emails from real people unread 2h+ (Draft a reply / Dismiss), overdue own tasks (Done / Tomorrow / Drop), paper ideas that opened or hit review (Keep / Close on paper), new holdings with no thesis (Write it / Skip), dashboard changes (Apply / Reject). New ones go to Discord #alerts with signed one-tap links (`/a/decide` shows a confirm button; nothing happens on GET, link previewers are ignored). Nothing is sent, bought or sold.
- **History layer** (`agent/history.py`, every 15 min): headlines, email, alerts, briefs, agent notes, chats, decisions, focus sessions and the portfolio value go into `data/history.db`. **Ctrl+K** (or the search icon) searches it; Enter asks the local model, which answers from the matches with sources. Both bots get `search_history`.
- **Now** (Today card): the one next thing (meeting within 2h, overdue task, open decision, next deadline) and a focus session (15/25/50/90 min). Focus runs on the PC (`agent/focus.py`): silences Windows notifications, minimizes windows, holds non-urgent alerts (sent when you finish), optionally closes `[focus] close_apps` and opens the task's link; all undone at the end, logged to history. Switches under "on this PC".
- **Research studio** (Markets, under the heatmap): type a ticker or topic. Within a second the header (price, valuation, implied move, 52-week), the chart (news/filing/event/thesis markers, ±1σ implied range, analyst target) and the documents (Yahoo news with images, filings, events, your thesis, history) fill in, while the local model writes a research note live on the left. "Deep research" queues the Hermes job and shows its note there too.
- **Decision journal** (Markets): thesis, sell-if, horizon, conviction per holding. Stock/news alerts that mention it are judged by the local model (intact / weakened / broken; broken alerts you). Report card: return since written vs the S&P 500, by conviction.
- **Options thesis** (Markets): "NVDA to 160 by March" -> expected move (ATM straddle), implied vol, risk-neutral odds, the nearest contract and its break-even. Delayed yfinance quotes; information only.
- **Signal lab** (Markets): rules from indicators (RSI, SMAs, returns, 52-week distance, volume ratio...), no code. Backtest on ~3y of your tickers vs SPY and random entries; saved rules run live after each close (alerts in #markets) and get scored. Paper only.
- **Change it** (Customize, or ask the admin bot): OpenCode builds the change in `data/selfedit/<id>/repo` (a copy without data, secrets or .git). Only file edits inside the copy are approved; commands are denied. You get a preview at `/preview/<id>/`, a diff, and Apply / Reject. Apply refuses if you edited the same files since, then rebuilds the page and restarts the server if Python changed. Nothing is committed.

## Heatmap
The **Markets** tab's heatmap shows every ticker in your market lists as a treemap (moved here from Microvest MarketInfo).
- Lists are the same ones as the Markets card (Edit there, or use the "In lists" chips on a stock). Pick a list or All.
- **Color**: day / week / month change. **Group**: by sector (looked up once, cached in `data/sectors.json`) or by list. **Size**: dollar volume or equal.
- Click a tile (or a ticker on the Markets card, or type any ticker in the search box) for its panel: candlestick chart, 1M-2Y range,
  24 indicators (SMA/EMA/VWAP/Bollinger/Ichimoku/RSI/MACD/...), 52-week range, RSI, distance from SMA 50/200. ← → step through tiles, Esc closes.
- Links: `#heatmap` and `#heatmap?t=NVDA`. Quotes refresh every minute while the tab is open (cached 60s on the server).
- Code: `agent/heatmap.py` + `agent/indicators.py` and `web-next/components/heatmap/` (UI). Tests: `tests/test_heatmap.py`.
