"""Getting videos in with no forms: drag files onto the Season page, or drop them in the watched folder.

Everything else (team = yours, which match, which alliance) is worked out afterwards from the
recording time and the official results, so the only thing a person ever supplies is the video.
"""
import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session, func, select

from . import autopilot, metrics, official, settings
from .api import VIDEO_TYPES, _get_or_create_team, save_video
from .db import VIDEO_DIR, engine, get_session
from .models import Match, Team
from .seasons import default_season_key

router = APIRouter(prefix="/api")
_stop = threading.Event()
_thread: Optional[threading.Thread] = None
POLL_S = 5
RETRY_OFFICIAL_S = 600


def our_team(session: Session) -> Optional[int]:
    """The configured team, else the team with the most matches (so it works before anyone opens Settings)."""
    configured = settings.load()["our_team"]
    if configured:
        return int(configured)
    row = session.exec(select(Team.number, func.count(Match.id)).join(Match, Match.team_id == Team.id)
                       .group_by(Team.id).order_by(func.count(Match.id).desc())).first()
    return row[0] if row else None


def new_match(session: Session, team_number: int, original_name: str, key: Optional[str]) -> Match:
    team = _get_or_create_team(session, team_number, None)
    match = Match(team_id=team.id, season_key=default_season_key(), match_label="auto", alliance="red",
                  video_original_name=original_name, import_key=key,
                  notes="Imported automatically: label, alliance and event come from the official results.")
    session.add(match)
    session.commit()
    session.refresh(match)
    return match


def import_path(session: Session, path: Path) -> Optional[Match]:
    """Import one video file from disk (moves it into the app's storage). None if already imported."""
    team = our_team(session)
    if team is None:
        raise ValueError("Set your team number in Settings first.")
    key = f"{path.name}:{path.stat().st_size}"
    if session.exec(select(Match).where(Match.import_key == key)).first():
        path.unlink(missing_ok=True)
        return None
    match = new_match(session, team, path.name, key)
    dest = VIDEO_DIR / f"match{match.id}_{path.name}"
    shutil.move(str(path), dest)
    match.video_path = str(dest)
    session.add(match)
    session.commit()
    autopilot.enqueue(match.id)
    return match


def _stable(path: Path, seen: dict) -> bool:
    """A file is finished copying when its size stops changing between two polls."""
    size = path.stat().st_size
    ok = size > 0 and seen.get(path) == size
    seen[path] = size
    return ok


def scan_once(seen: dict) -> int:
    folder = Path(settings.load()["watch_dir"])
    folder.mkdir(parents=True, exist_ok=True)
    count = 0
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.suffix.lower() in VIDEO_TYPES and _stable(path, seen):
            try:
                with Session(engine) as session:
                    count += bool(import_path(session, path))
            except Exception:  # a locked or odd file: leave it, try again next poll
                continue
            seen.pop(path, None)
    return count


def _loop() -> None:
    seen: dict = {}
    last_retry = 0.0
    while not _stop.wait(POLL_S):
        try:
            scan_once(seen)
            if time.time() - last_retry > RETRY_OFFICIAL_S:
                last_retry = time.time()
                retry_offline()
        except Exception:
            pass


def retry_offline() -> None:
    """Matches analyzed while the laptop was offline get their official results when it's back online."""
    with Session(engine) as session:
        waiting = [m.id for m in session.exec(select(Match).where(Match.analysis_status == "done"))
                   if m.analysis_json and (json.loads(m.analysis_json).get("official") or {}).get("status") == "unavailable"]
    for mid in waiting:
        autopilot.refresh_official(mid)


def start_watcher() -> None:
    global _thread
    if os.environ.get("FTC_NO_WORKER") == "1" or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="inbox", daemon=True)
    _thread.start()


def stop_watcher() -> None:
    _stop.set()


# ---------- routes ----------

class SettingsUpdate(BaseModel):
    our_team: Optional[int] = Field(default=None, ge=1, le=99999)
    watch_dir: Optional[str] = Field(default=None, max_length=500)
    anthropic_key: Optional[str] = Field(default=None, max_length=300)  # "" removes it


@router.get("/settings")
def read_settings(session: Session = Depends(get_session)):
    s = settings.load()
    inferred = our_team(session)
    key = s.pop("anthropic_key", None)  # the key itself is never sent back to the browser
    return {**s, "has_anthropic_key": bool(key), "team": inferred, "needs_setup": inferred is None, "default_watch_dir": str(settings.DEFAULT_WATCH)}


@router.put("/settings")
def write_settings(data: SettingsUpdate, session: Session = Depends(get_session)):
    changes = data.model_dump(exclude_unset=True)
    if changes.get("watch_dir"):
        try:
            Path(changes["watch_dir"]).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(422, f"Can't use that folder: {exc}") from exc
    settings.save(changes)
    return read_settings(session)


@router.post("/inbox/upload")
async def inbox_upload(files: list[UploadFile], session: Session = Depends(get_session)):
    """Several videos at once. Each gets analyzed on its own; failures are reported per file."""
    team = our_team(session)
    if team is None:
        raise HTTPException(409, "Enter your team number first (Settings, or the box on the Season page).")
    results = []
    for f in files:
        try:
            if Path(f.filename or "").suffix.lower() not in VIDEO_TYPES:
                raise HTTPException(415, "Not a video file")
            match = new_match(session, team, Path(f.filename).name, None)
            await save_video(session, match, f)  # also queues the analysis
            results.append({"name": f.filename, "match_id": match.id, "ok": True})
        except HTTPException as exc:
            results.append({"name": f.filename, "ok": False, "error": exc.detail})
    return {"results": results}


@router.get("/season/overview")
def season_overview(team: Optional[int] = None, session: Session = Depends(get_session)):
    number = team or our_team(session)
    if number is None:
        return {"team": None, "rows": [], "events": [], "growth": {}, "metrics": [], "counts": {}}
    return metrics.overview(session, number)


@router.post("/analysis/rerun-all", status_code=202)
def rerun_all(session: Session = Depends(get_session)):
    ids = [m.id for m in session.exec(select(Match)) if m.video_path and Path(m.video_path).exists()]
    for mid in ids:
        autopilot.enqueue(mid)
    return {"queued": len(ids)}
