"""Run with:  uvicorn app.main:app --reload   (from the backend/ folder)
To let the phone recorder connect, add:  --host 0.0.0.0
"""
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import autopilot, detect, inbox, live, phone, recoil, scoreboard
from .api import router
from .db import init_db
from .seasons import load_seasons


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    load_seasons()  # fail fast if a season config is broken
    phone.get_token()  # create the pairing code on first run
    autopilot.start_worker()
    inbox.start_watcher()
    yield
    inbox.stop_watcher()
    autopilot.stop_worker()


app = FastAPI(title="FTC Video Analyzer", version="0.4.0", lifespan=lifespan)


@app.middleware("http")
async def network_guard(request: Request, call_next):
    """Other devices on the network may only reach the phone upload routes."""
    refused = phone.check_network_access(request)
    if refused:
        status, message = refused
        return JSONResponse({"detail": message}, status_code=status)
    return await call_next(request)


# The Vite dev server runs on :5173 during development.
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(router)
app.include_router(phone.router)
app.include_router(detect.router)
app.include_router(scoreboard.router)
app.include_router(autopilot.router)
app.include_router(inbox.router)
app.include_router(live.router)
app.include_router(recoil.router)


@app.get("/api/health")
def health():
    return {"ok": True}


# If the frontend has been built (npm run build), serve it from here too,
# so the whole app runs from one command on one port.
DIST = Path(os.environ.get("FTC_DIST_DIR", Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"))
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        file = DIST / path
        if path and file.is_file() and DIST in file.resolve().parents:
            return FileResponse(file)
        return FileResponse(DIST / "index.html")
