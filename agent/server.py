"""The dashboard web server: builds the FastAPI app, starts the background loops, and serves the page.

Request flow: the page (web-next/out, a static Next.js export) calls /api/... routes. Those live in
agent/routes/ (one file per area), agent/chat/api.py (the Chat tab's agent) and heatmap/api.py. They read
data/snapshot.json, which the loops in background.py keep fresh from agent/sources/.
Run it with `dash serve` (uvicorn agent.server:app on 127.0.0.1:8787).
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse

from . import background
from .agents.api import router as agents_router
from .chat.api import router as chat_router
from .config import ROOT
from .routes import alerts, autopilot, chats, dashboard, decisions, history, ideas, invest, markets, model, power, setup, tasks, workbench
from heatmap.api import router as heatmap_router

NEXT_OUT = ROOT / "web-next" / "out"
CLASSIC = ROOT / "web" / "index.html"  # the old single-file page, used until web-next is built


@asynccontextmanager
async def _lifespan(_app):
    background.start()
    yield


app = FastAPI(title="Vivaan Dashboard", lifespan=_lifespan)

for r in (autopilot, dashboard, tasks, markets, alerts, ideas, invest, setup, model, power, chats, history, decisions, workbench):
    app.include_router(r.router)
app.include_router(chat_router, prefix="/api/chat")
app.include_router(chat_router, prefix="/api/jarvis", include_in_schema=False)  # old path, for pages cached before the rename
app.include_router(agents_router)  # Chat tab modes: Hermes / OpenCode over ACP
app.include_router(heatmap_router)


@app.get("/")
def index():
    """Next.js app if it's been built (web-next/out), else the classic page."""
    if (NEXT_OUT / "index.html").exists():
        return FileResponse(NEXT_OUT / "index.html", headers={"Cache-Control": "no-cache"})  # rebuilds show on reload
    return FileResponse(CLASSIC)


@app.get("/classic")
def classic():
    return FileResponse(CLASSIC)


# Next.js static assets (/_next/..., manifest, icon). Mounted last so /api routes win.
if NEXT_OUT.exists():
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=NEXT_OUT, html=True), name="next")
