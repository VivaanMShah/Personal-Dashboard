# Personal dashboard agent

One page with your tasks (Carmen, Google Calendar, Gmail, Notion, plus your own), market numbers and a heatmap, market/world headlines, a short daily brief, and a Chat tab backed by your local model (Basalt). Runs on the Windows PC, you open it from the laptop over SSH.

## How it saves tokens
- Python pulls all the data. No LLM involved.
- Every AI job (brief, ideas, email check, breaking-news scoring, ask box) runs on your local model through `agent/llm/jobs.py`. With `[ai] claude_fallback = false` (the default) nothing goes to Claude: when the model is off the job is skipped and the last result stays up.
- The brief sees a ~1.5k token digest (titles only), and is skipped when nothing changed, during quiet hours (1–7am), and if the last one is under 2 hours old.
- `Refresh + brief` / `dash refresh --brief` forces a new one.
- Running `claude` in this folder reads `data/snapshot.json` instead of re-fetching (see CLAUDE.md).

## Repo map
```
dash.py / dash.cmd         the `dash` CLI (serve, refresh, add, tasks, done, brief, chat, auth, autostart)
agent/                     the backend (Python, FastAPI)
  server.py                builds the app, mounts every router, serves the page
  background.py            refresh loops (full / tasks / news / email / breaking) + the minute alerts tick
  autopilot.py             event-driven agent: senses what changed, decides (rules + local model), acts with Undo; arranges Today
  config.py                paths and config.toml (load, set_value)
  store.py                 your own tasks + dismissed items (data/tasks.db)
  refresh.py               runs every source in parallel -> data/snapshot.json; live_snapshot() for the page
  brief.py                 the daily brief (digest + local model)
  breaking.py              breaking news: Reddit/Google News, model scoring, grouping duplicates
  email_filter.py          keeps real-person mail: header rules, then one cached model check
  assistant.py             Ideas card + ask box (safe actions on your own task list)
  holdings.py              Robinhood positions (data/holdings.json) priced live
  market_lists.py          your ticker lists (data/market_lists.json)
  sources/                 one file per data source (carmen, google_src, notion, market, news)
  routes/                  HTTP routes, one file per area (dashboard, tasks, markets, alerts, ideas, invest, setup, model, chats,
                           history (+ /api/brain), decisions (+ /a/decide), workbench (journal, selfedit, /preview, focus, options, signals))
  llm/                     local model plumbing: local.py (find Basalt), client.py, jobs.py, process.py (Start/Stop),
                           stats.py, claude_cli.py, text.py
  agents/                  the Chat tab's modes: Hermes / OpenCode over ACP. acp.py (client), modes.py,
                           sessions.py (chat <-> ACP session, events), api.py (/api/agent/*), jobs.py (headless Hermes notes)
  mcp_server.py            the dashboard as an MCP server (tasks, email, calendar, portfolio, news, brief, add_task,
                           search_history, get_decisions, get_journal; propose_dashboard_change only for the admin profile)
  history.py               history layer: everything seen goes into data/history.db (SQLite + FTS5 keyword search)
  brain.py                 second brain: search history, local model answers with numbered sources
  decisions.py             decision inbox: what needs your call -> data/decisions/*.json, one-tap safe actions
  journal.py               investing decision journal: thesis per holding, checked against news, scored vs the S&P 500
  selfedit.py              self-editing dashboard: OpenCode builds a change in a sandbox copy, you Apply/Reject
  research.py              research studio: everything about a ticker/topic in one call + a streamed local-model note
  focus.py                 focus sessions that act on the PC (silence toasts, minimize, hold alerts, close apps), undone after
  chat/                    the older built-in agent (no longer in the Chat tab; tools reused by mcp_server.py):
                           api.py, loop.py, policy.py, tools/, memory.py, rag.py, web.py, desktop.py + mcp.py
  alerts/                  routines.py (reminders, market moves, routines -> toast + ntfy; push() for other loops),
                           custom.py (alerts you set: price / % move / reminder), links.py (signed /a/done links)
  invest/                  research desk: tickers.py (spot your stocks in headlines), quotes.py, events.py (earnings, FOMC),
                           filings.py (SEC), screens.py (unusual moves), risk.py, ideas.py (paper trade ideas), loop.py,
                           options.py (options thesis card), signals.py (signal lab: rules, backtests, live tracking)
heatmap/                   market heatmap backend (tiles, history, indicators) -> /api/heatmap
web-next/                  the page (Next.js static export -> web-next/out)
  app/                     page.jsx (tabs), layout.jsx, globals.css (base), brutal.css (theme layer), assistant.css
  components/today/        Today tab: board, Now (+ focus timer), Decisions, brief, tasks + timeline, ideas, email, headlines, alerts, agent notes
  components/markets/      Markets tab: portfolio, market lists, research desk + trade ideas, Journal, Thesis (options), Signals (+ components/heatmap/)
  components/chat/         Chat tab: ChatTab, messages, model stats panel, saved chats
  components/log/          Log tab: tool audit log + memories
  components/shared/       api helpers, prefs (theme/layout), Customize drawer (+ SelfEdit "Change it"), Brain (Ctrl+K), Markdown
web/index.html             old single-file page (/classic)
tests/                     pytest suite (fake model, no network)
data/                      runtime state (snapshot, tasks.db, logs, chats); not in git
secrets/                   Google token (never share); not in git
```

**How a request flows:** the page calls `/api/...` → a router in `agent/routes/` (or `agent/chat/api.py`, `heatmap/api.py`) → it reads `data/snapshot.json` via `refresh.live_snapshot()` (kept fresh by `background.py` from `agent/sources/`) or calls a helper module. A Chat message goes `ChatTab.jsx` → `POST /api/agent/chat` → `agents/sessions.py` → Hermes or OpenCode (an ACP process, which calls Basalt and the dashboard MCP server) → events streamed back as SSE.

## Setup (on the PC)
Needs Python 3.11+ and Claude Code logged in (`claude` works in a terminal).

```powershell
cd C:\path\to\vivaan-dash
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```
This creates the venv, makes `config.toml`, adds `dash` to PATH and starts the server at logon (hidden, restarts on crash). Then fill in `config.toml`:

**Carmen** (easiest): Carmen → Calendar → Calendar Feed → copy the link → `ics_url`.
For the real to-do list (skips submitted work), make a token in Account → Settings → New Access Token → `api_token`.

**Google Calendar + Gmail** (read-only):
1. console.cloud.google.com → new project → enable *Google Calendar API* and *Gmail API*.
2. OAuth consent screen → External → add yourself as a test user.
3. Credentials → Create OAuth client ID → *Desktop app* → download JSON → save as `secrets\google_credentials.json`.
4. On the PC itself (not over SSH, it opens a browser): `dash auth google`.

**Notion**: notion.so/my-integrations → new integration → copy secret → `token`. Open your tasks database → ••• → Connections → add the integration. Copy the database ID from its URL. Set the property names if yours aren't `Name` / `Due` / `Status`.

**Markets**: edit `watchlist` in config.

Restart after editing config: `Restart-ScheduledTask`, or just `Stop-ScheduledTask VivaanDashboard; Start-ScheduledTask VivaanDashboard`.

## Settings page
Header > sliders button > **Settings** (or open `/#settings`): paste your Carmen, Notion, Google, Reddit and alert details, press Save, then Test. It writes `config.toml`, which git ignores. Saved secrets are never shown again.

## Use it from the laptop
The server only listens on 127.0.0.1, so nothing is exposed. Tunnel it:

```powershell
ssh -N -L 8787:127.0.0.1:8787 shahv@vivaan-pc
```
(`vivaan-pc` = Tailscale name, or the PC's IP.) Then open http://localhost:8787 on the laptop.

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
ssh shahv@vivaan-pc dash refresh          # refresh now
ssh shahv@vivaan-pc dash refresh --brief  # refresh + new brief
ssh shahv@vivaan-pc dash add "Study for 4181H midterm" --due 2026-12-01T09:00
ssh shahv@vivaan-pc dash brief
```

## Local model (Basalt)
`[basalt] url` in config.toml points at Basalt (OpenAI-style `/v1/chat/completions`). Every local-model call goes through `agent/llm/local.py`; the page talks to it through the dashboard server, so the laptop needs only one tunnel. The Chat tab's **Start** button runs `[basalt] start_cmd` (log in `data/llama.log`). `[llamacpp]` / `[strata]` sections still work if you add them back (see config.example.toml).

## Chat tab (Hermes + OpenCode)
Open the **Chat** tab (phone: bottom bar) and pick a mode in the header. Code: `agent/agents/`. Both agents run on Basalt and talk to the dashboard over ACP (`hermes acp`, `opencode acp`); one agent process per open chat (at most 3, idle ones close after 30 min).

| Mode | Agent | What it does |
|---|---|---|
| **Chat** | Hermes, low reasoning | quick answers, dashboard data, web search |
| **Code** | OpenCode, build mode | works in the folder box in the header (default `C:\Github`, remembered per chat) |
| **Research** | Hermes, medium reasoning | told to load the `arxiv`, `grounded-citations` and `blocked-page-recovery` skills; cites sources |
| **Think** | Hermes, high reasoning | slower, careful answers |

Modes and their skills are in `agent/agents/modes.py` (ACP can't preload skills, so the mode's instruction names them with the first message after you switch).

**Safety**
- Hermes runs as `hermes acp` on your default profile. `%LOCALAPPDATA%\hermes\config.yaml` (backup `config.yaml.bak-before-dashboard-acp`) sets `platform_toolsets.acp: [memory, session_search, skills, todo, web]`, so ACP gets no terminal, file or code tools (CLI, Discord and WhatsApp are unchanged). The dashboard checks that line before starting Hermes and refuses if it's missing or lists terminal/file/code tools (`modes.check_acp_tools`). Edits ask (`edit_approval_policy = ask`). The older `dashboard` profile is no longer used.
- OpenCode is started with `OPENCODE_CONFIG_CONTENT` setting `edit`, `bash`, `webfetch` and `external_directory` to `ask`: every edit and command shows Approve / Deny / Always this chat.
- The dashboard asks nothing else of the agents: file and terminal requests from them are refused.

**Same chats as Hermes**: each Hermes chat here is a Hermes session (`agent_session` on the chat), so it shows in `hermes sessions list` with the title Hermes gives it. The chat list also shows Hermes sessions not opened here yet (read from Hermes' `state.db`, read-only). Clicking one started over ACP reopens it (`session/load`) and continues it in place. One from the CLI, Discord or WhatsApp is read with `hermes sessions export` and continues in a new Hermes session, since Hermes' ACP can only reopen ACP sessions. Edit / Regenerate / Delete-a-message send `/undo N` so Hermes drops the same turns. Renaming a chat renames the Hermes session, and deleting one deletes it in Hermes too (after a confirm).

**Dashboard data**: every session gets the `dashboard` MCP server (`python -m agent.mcp_server`): `get_tasks`, `get_calendar`, `get_email`, `get_brief`, `get_market`, `get_news`, `get_portfolio`, `search_dashboard`, `get_time` (read-only) and `add_task`.

Optional overrides in config.toml: `[agents] hermes`, `opencode` (paths), `hermes_profile`, `code_dir`.

## Built-in agent (agent/chat/, not in the Chat tab)
The earlier chat agent is still in the repo and its routes still answer at `/api/chat/*` (settings `config.toml [jarvis]`); the page no longer uses it. Its dashboard tools are what `mcp_server.py` exposes.

**Tiers** (`agent/chat/policy.py`)
- **auto**: reads (tasks, brief, market, news, files in allowed folders, time, clipboard), notify.
- **ask**: Approve / Deny / Approve-all-this-session in the UI: write files, PowerShell, open apps/URLs, add/complete tasks. `escalate_to_claude` always asks and shows the exact prompt.
- **blocked**: never runs: `~/.ssh`, `secrets/`, browser profiles, password managers, registry edits, format/diskpart, Defender/firewall changes, `iex`/`Invoke-Expression`, recursive deletes outside allowed folders. Paths are checked after expanding `~`, env vars, `..` and junctions.
- Once a turn reads outside text (news, files, clipboard, command output, Claude), every ask-tier call needs approval again and the card says *triggered after reading external content*.

**Stop**: the Stop button, or `dash chat stop` (also kills a running PowerShell). **Audit log**: Log tab, `dash chat log`, or `data/jarvis_log.jsonl`.

**Add a tool**: in the matching file under `agent/chat/tools/` (e.g. `pc.py`)
```python
@tool("disk_free", "Free space per drive.", tier=AUTO)
def disk_free(args, ctx):
    return run_proc(["powershell", "-NoProfile", "-Command", "Get-PSDrive -PSProvider FileSystem | ft -a"], ctx, 15)
```
Set `path_args=` / `command_arg=` so the policy checks them, and `external=True` if the result is outside text.

**Tests**: `.venv\Scripts\python -m pytest -q tests` (fake LLM, no model needed).

## Web app (Next.js)
`web-next/` is the UI. `npm run build` there writes `web-next/out`, which the Python server serves at `/` (old page at `/classic`). For live editing: `npm run dev` (port 3000, proxies `/api` to 8787).

**Phone**: `tailscale serve --bg 8787` serves it over HTTPS to your tailnet only (server stays on 127.0.0.1). Open `https://<this-pc>.<tailnet>.ts.net` on the phone → Share → Add to Home Screen.

### Desktop control (Operator mode)
Operator mode adds Windows desktop control via [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) (`uvx windows-mcp serve`, started on first use; needs `uv`). Code: `agent/chat/desktop.py`.

Desktop tools come from `config.toml [jarvis.desktop]`. `Snapshot`/`WaitFor`/`Wait` are **auto** (Snapshot/WaitFor also count as external content); `App`, `Click`, `Type`, `Scroll`, `Move`, `Shortcut`, `MultiSelect`, `MultiEdit`, `Process` are **ask**. Windows-MCP's own PowerShell, FileSystem, Registry, Clipboard and Scrape are **not exposed**. Text typed with `Type` and app launches are also checked against the command blocklist. Stop kills the Windows-MCP process mid-action; it restarts next time.

### Memory
Say "remember that …" and the agent saves it in `data/jarvis.db` (`facts` for short facts, `notes` for longer text). Tools: `remember` (auto, but asks once the turn has read outside content so pages/emails can't plant memories), `recall` (auto), `forget` (ask). Each request puts at most 10 facts that match the message (SQLite FTS5 keyword search) into the system prompt, never the whole table. See and delete memories on the **Log** tab. Embeddings aren't used; add them only if keyword search misses things.

## Routines and alerts
A background loop runs every minute (`agent/alerts/routines.py`). It never calls Claude.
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
- **Your stocks in the news:** breaking stories are tagged with your holdings/watchlist tickers (`invest/tickers.py`). A confirmed, high-scoring story about a stock you hold sends a "Your stocks" alert, and the model says how it could affect the holding.
- **Coming up:** earnings and ex-dividend dates (Yahoo, every 12h), FOMC decisions (federalreserve.gov) and your `[invest] macro` dates. Alerts the evening before a holding reports and the morning of a Fed decision.
- **Unusual moves:** volume 2x+, 52-week highs/lows, 3%+ gaps, RSI extremes, checked during market hours. Strong signals on holdings alert.
- **SEC filings:** 8-K (with plain-English item names), 10-Q/K, insider Form 4s ("CFO sold 10,000 sh at $150"), 13D/G. Needs `[invest] sec_user_agent`.
- **Portfolio check:** concentration, sector weight, correlated pairs, drawdown from the 6-month peak, a bad day. Warnings alert once a day.
- **Trade ideas:** yours or Hermes', tracked on paper: entry trigger, stop, target, review date; alerts when one fires; a scorecard (win rate, average, by source). **Ask Hermes** queues an ideas job that calls `add_trade_idea`.
- **Your alerts** (Alerts card): ask Hermes "tell me if NVDA drops 5%" or "remind me Friday 6pm". Tools `add_alert`/`add_reminder` in the dashboard MCP server; each fires once.
- **Agent notes** (Today card, `agent/agents/jobs.py`): headless Hermes runs that write a Markdown note: overnight research, earnings preview/recap, weekly review, study plan, or a research request. Any tool permission it asks for is denied. **Draft reply** on an email asks Hermes for a reply you copy or open in your mail app; it never sends.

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
- Code: `heatmap/` (Python: `data.py`, `indicators.py`, `sectors.py`, `api.py`) and `web-next/components/heatmap/` (UI). Tests: `tests/test_heatmap.py`.
