# Personal Dashboard

My personal dashboard. It puts my tasks, calendar, email, news and stocks on one page, with an AI model running on my own PC working behind it.

I built it around my own setup, so it isn't a product you install and go. I'm sharing it so you can see how it works and borrow ideas for your own.

## What it does

- **Today:** a short daily brief, what's due, email from real people, breaking news and a few suggestions for what to do next.
- **Markets:** a heatmap, my portfolio, research on any ticker, and trade ideas tracked on paper. It never places trades.
- **Chat:** talk to the local model about anything on the dashboard, do research, or have it work on code.

## How it works

1. Python collects everything on a timer and saves it to one file, `data/snapshot.json`. No AI is involved in this step.
2. The page reads that file, so it loads fast and still works when the model is off.
3. The local model gets small jobs: write the brief, score a headline, decide whether an email matters.
4. Chat runs on [Hermes Agent](https://github.com/NousResearch/hermes-agent), and [OpenCode](https://opencode.ai) handles code. Both can see the dashboard's data through an MCP server.

The backend is Python (FastAPI) and the page is Next.js. My model is Qwen on [Basalt](https://github.com/jesdga95/basalt), but any OpenAI-style server should work, such as Ollama, LM Studio or llama.cpp.

## Ideas worth borrowing

- **Use normal code first and AI second.** Most emails are filtered by simple rules. The model only sees the few that are unclear. See [`email_filter.py`](agent/email_filter.py).
- **Don't let the model have the final say on a score.** It rates each headline, then fixed rules adjust the number for repeats, opinion pieces and how many outlets are reporting it. See [`breaking.py`](agent/breaking.py).
- **Give your data to the agent through MCP.** Then you can swap the agent without rebuilding everything. See [`mcp_server.py`](agent/mcp_server.py).
- **Ask before anything risky.** Code edits and commands wait for approval.

## Trying it

It's built for Windows. You need Python 3.11+, Node.js and, for the AI parts, a local model server.

```powershell
git clone https://github.com/VivaanMShah/dash.git
cd dash
npm --prefix web-next install
npm --prefix web-next run build
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

The setup script also adds `dash` to your PATH and starts the server every time you log in. Run `dash autostart off` to stop that.

Open http://127.0.0.1:8787, go to Settings, and fill in only what you use. For a portfolio, upload a CSV from your broker, or have Claude Code sync it through the Robinhood connector (read only). Calendar, email, Notion, Hermes and OpenCode are all optional.

The page has no login, so keep it on your own machine and don't put it on the public internet. Settings saves your keys in `.env` and the rest in `config.toml`. Your data goes in `data/`. Git ignores all of it.

The full setup steps, repo map and notes on each feature are in [docs/DETAILS.md](docs/DETAILS.md).
