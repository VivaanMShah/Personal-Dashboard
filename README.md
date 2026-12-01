# Personal dashboard agent

One page with your tasks (Carmen, Google Calendar, Gmail, Notion, plus your own), market numbers, market/world headlines, a short Claude brief, and a local model chat panel for Strata. Runs on the Windows PC, you open it from the laptop over SSH.

## How it saves tokens
- Python pulls all the data. No LLM involved.
- Claude is called once per refresh at most, on **Haiku**, with a ~1.5k token digest (titles only, no article text), no tools, and a tiny system prompt.
- The brief is skipped when nothing changed, during quiet hours (1–7am), and if the last one is under 2 hours old. So the hourly refresh is mostly free.
- `Refresh + brief` / `dash refresh --brief` forces a new one.
- Running `claude` in this folder reads `data/snapshot.json` instead of re-fetching (see CLAUDE.md).

Rough cost: about 8–10 Haiku calls a day at ~2k tokens each.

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

## Use it from the laptop
The server only listens on 127.0.0.1, so nothing is exposed. Tunnel it:

```powershell
ssh -N -L 8787:127.0.0.1:8787 shahv@vivaan-pc
```
(`vivaan-pc` = Tailscale name, or the PC's IP.) Then open http://localhost:8787 on the laptop.

Commands over SSH:
```
ssh shahv@vivaan-pc dash refresh          # refresh now
ssh shahv@vivaan-pc dash refresh --brief  # refresh + new brief
ssh shahv@vivaan-pc dash add "Study for 4181H midterm" --due 2026-12-01T09:00
ssh shahv@vivaan-pc dash brief
```

## Strata
Put its local address in `[strata] url`. The panel sends chats through the dashboard server to `<url>/v1/chat/completions` (OpenAI-style), so the laptop doesn't need a second tunnel. If Strata uses a different API, change `strata_chat()` in `agent/server.py`.

## Files
```
dash.py / dash.cmd     CLI
agent/sources/         one file per data source
agent/refresh.py       collects everything -> data/snapshot.json
agent/brief.py         the only Claude call
agent/server.py        web server + hourly loop
web/index.html         the page
data/                  snapshot + your tasks (tasks.db)
secrets/               Google token (never share)
```

## Jarvis (local agent)
A chat agent on your local model that can use tools on the PC. Open the **Jarvis** tab (phone: bottom bar).

**Setup**
1. Start llama-server with tool calling: `llama-server -m <qwen.gguf> --jinja -c 32768 --port 8080`
2. `config.toml` → `[strata] url = "http://127.0.0.1:8080"`, restart the server.
3. Allowed folders and the blocklist live in `config.toml [jarvis]`.

**Tiers** (`agent/jarvis/policy.py`)
- **auto**: reads (tasks, brief, market, news, files in allowed folders, time, clipboard), notify.
- **ask**: Approve / Deny / Approve-all-this-session in the UI: write files, PowerShell, open apps/URLs, add/complete tasks. `escalate_to_claude` always asks and shows the exact prompt.
- **blocked**: never runs: `~/.ssh`, `secrets/`, browser profiles, password managers, registry edits, format/diskpart, Defender/firewall changes, `iex`/`Invoke-Expression`, recursive deletes outside allowed folders. Paths are checked after expanding `~`, env vars, `..` and junctions.
- Once a turn reads outside text (news, files, clipboard, command output, Claude), every ask-tier call needs approval again and the card says *triggered after reading external content*.

**Stop**: the Stop button, or `dash jarvis stop` (also kills a running PowerShell). **Audit log**: Log tab, `dash jarvis log`, or `data/jarvis_log.jsonl`.

**Add a tool**: in `agent/jarvis/tools.py`
```python
@tool("disk_free", "Free space per drive.", tier=AUTO)
def disk_free(args, ctx):
    return run_proc(["powershell", "-NoProfile", "-Command", "Get-PSDrive -PSProvider FileSystem | ft -a"], ctx, 15)
```
Set `path_args=` / `command_arg=` so the policy checks them, and `external=True` if the result is outside text.

**Tests**: `.venv\Scripts\python -m pytest` (fake LLM, no model needed).

## Web app (Next.js)
`web-next/` is the UI. `npm run build` there writes `web-next/out`, which the Python server serves at `/` (old page at `/classic`). For live editing: `npm run dev` (port 3000, proxies `/api` to 8787).

**Phone**: `tailscale serve --bg 8787` serves it over HTTPS to your tailnet only (server stays on 127.0.0.1). Open `https://<this-pc>.<tailnet>.ts.net` on the phone → Share → Add to Home Screen.

### Desktop control (Phase 2)
Profile switch in the Jarvis header:
- **Chat**: no tools (cheapest, fastest).
- **Assistant** (default): the built-in tools above.
- **Operator**: adds Windows desktop control via [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) (`uvx windows-mcp serve`, started on first use; needs `uv`).

Desktop tools come from `config.toml [jarvis.desktop]`. `Snapshot`/`WaitFor`/`Wait` are **auto** (Snapshot/WaitFor also count as external content); `App`, `Click`, `Type`, `Scroll`, `Move`, `Shortcut`, `MultiSelect`, `MultiEdit`, `Process` are **ask**. Windows-MCP's own PowerShell, FileSystem, Registry, Clipboard and Scrape are **not exposed**. Text typed with `Type` and app launches are also checked against the command blocklist. Stop kills the Windows-MCP process mid-action; it restarts next time.

### Memory (Phase 3)
Say "remember that …" and Jarvis saves it in `data/jarvis.db` (`facts` for short facts, `notes` for longer text). Tools: `remember` (auto, but asks once the turn has read outside content so pages/emails can't plant memories), `recall` (auto), `forget` (ask). Each request puts at most 10 facts that match the message (SQLite FTS5 keyword search) into the system prompt, never the whole table. See and delete memories on the **Log** tab. Embeddings aren't used; add them only if keyword search misses things.

## Routines and alerts (Phase 4)
A background loop runs every minute (`agent/jarvis/routines.py`). It never calls Claude.
- **Routines** (`[[routines]]` in config.toml): morning brief at 8:00, market open recap at 9:35, market close recap at 16:05, weekdays only. Each one is built from the snapshot. If `[strata] url` is set, the local model rewrites it into a short note; if not, you get the plain facts. A routine runs once a day and only within 30 minutes of its time, so it won't send a stale one after a reboot. Market routines refresh the data first.
- **Alerts:** a task due within 24h, a watchlist stock moving ±3% or more, a calendar event within 15 min. Each alert is sent once, with the date and time stamped on it.
- **Delivery:** a Windows toast, plus a phone push when `[alerts] ntfy_topic` is set. Install the ntfy app and subscribe to that topic. Use a long random topic name, because anyone who knows it can read your alerts.
- **Alerts card** on the Today tab: a mute toggle for each alert kind, ▶ to run a routine now, Test to send a test alert, and recent alert history. State is kept in `data/alerts.json`.
