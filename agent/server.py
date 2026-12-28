"""The dashboard web server.

`dash serve` runs this with uvicorn on 127.0.0.1:8787. It mounts the API routes (each area of the dashboard
keeps its routes at the bottom of its own module), starts the background loops in loops.py, and serves the
page, which is the static Next.js build in web-next/out.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import (
    alerts,
    assistant,
    autopilot,
    config,
    decisions,
    heatmap,
    history,
    llm,
    loops,
    markets,
    power,
    refresh,
    robinhood,
    tasks,
    workbench,
)
from .config import ROOT
from .hermes import chat
from .invest import api as invest

PAGE = ROOT / "web-next" / "out"


@asynccontextmanager
async def _lifespan(_app):
    config.move_secrets()
    loops.start()
    yield


app = FastAPI(title="Dashboard", lifespan=_lifespan)

for router in (
    refresh.router,
    tasks.router,
    alerts.router,
    assistant.router,
    autopilot.router,
    decisions.router,
    history.router,
    markets.router,
    robinhood.router,
    heatmap.router,
    invest.router,
    workbench.router,
    chat.router,
    chat.chats_router,
    llm.router,
    power.router,
    config.router,
):
    app.include_router(router)


@app.get("/")
def index():
    if not (PAGE / "index.html").exists():
        return PlainTextResponse("The page isn't built yet. Run `npm run build` in web-next.", status_code=503)
    return FileResponse(PAGE / "index.html", headers={"Cache-Control": "no-cache"})  # so a rebuild shows on reload


# The page's own files (/_next/..., icons, manifest). Mounted last so the /api routes win.
if PAGE.exists():
    app.mount("/", StaticFiles(directory=PAGE, html=True), name="page")
