import csv
import io
import json
import shutil
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlmodel import Session, func, select

from . import autopilot
from .db import VIDEO_DIR, get_session
from .models import (ActionCreate, ActionUpdate, Competition, Match, MatchAction, MatchCreate,
                     MatchRead, MatchUpdate, Team)
from .seasons import Season, default_season_key, get_season, load_seasons
from .stats import TaggedAction, compute_match_stats, consistency, period_of

router = APIRouter(prefix="/api")

VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
               ".webm": "video/webm", ".mkv": "video/x-matroska"}
MAX_VIDEO_BYTES = 4 * 1024**3  # 4 GB
CHUNK = 1024 * 1024


# ---------- helpers ----------

def _get_or_create_team(session: Session, number: int, name: Optional[str]) -> Team:
    team = session.exec(select(Team).where(Team.number == number)).first()
    if not team:
        team = Team(number=number, name=name or None)
        session.add(team)
        session.flush()
    elif name and not team.name:
        team.name = name
    return team


def _get_or_create_competition(session: Session, name: Optional[str]) -> Optional[Competition]:
    if not name:
        return None
    comp = session.exec(select(Competition).where(Competition.name == name)).first()
    if not comp:
        comp = Competition(name=name)
        session.add(comp)
        session.flush()
    return comp


def _match_or_404(session: Session, match_id: int) -> Match:
    match = session.get(Match, match_id)
    if not match:
        raise HTTPException(404, "Match not found")
    return match


def _season_for(match: Match) -> Season:
    season = get_season(match.season_key)
    if not season:
        raise HTTPException(500, f"Season config '{match.season_key}' is missing from backend/seasons/")
    return season


def _actions(session: Session, match_id: int) -> list[MatchAction]:
    return list(session.exec(
        select(MatchAction).where(MatchAction.match_id == match_id).order_by(MatchAction.video_time)
    ))


def _read(session: Session, match: Match) -> MatchRead:
    team = session.get(Team, match.team_id)
    comp = session.get(Competition, match.competition_id) if match.competition_id else None
    count = session.exec(select(func.count()).select_from(MatchAction)
                         .where(MatchAction.match_id == match.id)).one()
    pending = session.exec(select(func.count()).select_from(MatchAction)
                           .where(MatchAction.match_id == match.id, MatchAction.source.in_(("auto", "scoreboard")),
                                  MatchAction.confirmed == False)).one()  # noqa: E712
    return MatchRead(
        id=match.id, team_number=team.number, team_name=team.name,
        competition_name=comp.name if comp else None, season_key=match.season_key,
        match_label=match.match_label, alliance=match.alliance, notes=match.notes,
        has_video=bool(match.video_path and Path(match.video_path).exists()),
        video_original_name=match.video_original_name, start_offset=match.start_offset,
        action_count=count, created_at=match.created_at,
        source="phone" if match.capture_id else "upload", recorded_at=match.recorded_at,
        camera_moved=match.camera_moved, moved_seconds=match.moved_seconds,
        goal_rois=json.loads(match.goal_rois) if match.goal_rois else [],
        training_ready=match.training_ready, auto_pending=pending,
        analysis_status=match.analysis_status, analysis_stage=match.analysis_stage,
        start_source=match.start_source,
    )


def _stats(session: Session, match: Match) -> dict:
    season = _season_for(match)
    tagged = [TaggedAction(a.event_type, a.video_time, a.confirmed, a.source) for a in _actions(session, match.id)]
    return compute_match_stats(tagged, season, match.start_offset)


# ---------- seasons ----------

@router.get("/seasons")
def list_seasons():
    return {"default": default_season_key(), "seasons": list(load_seasons().values())}


@router.get("/seasons/{key}")
def read_season(key: str):
    season = get_season(key)
    if not season:
        raise HTTPException(404, "Season not found")
    return season


# ---------- matches ----------

@router.get("/matches", response_model=list[MatchRead])
def list_matches(team_number: Optional[int] = None, session: Session = Depends(get_session)):
    query = select(Match).order_by(Match.created_at.desc())
    if team_number is not None:
        query = query.join(Team).where(Team.number == team_number)
    return [_read(session, m) for m in session.exec(query)]


@router.post("/matches", response_model=MatchRead, status_code=201)
def create_match(data: MatchCreate, session: Session = Depends(get_session)):
    season_key = data.season_key or default_season_key()
    if not get_season(season_key):
        raise HTTPException(422, f"Unknown season '{season_key}'")
    team = _get_or_create_team(session, data.team_number, data.team_name)
    comp = _get_or_create_competition(session, data.competition_name)
    match = Match(team_id=team.id, competition_id=comp.id if comp else None, season_key=season_key,
                  match_label=data.match_label, alliance=data.alliance, notes=data.notes)
    session.add(match)
    session.commit()
    session.refresh(match)
    return _read(session, match)


@router.get("/matches/{match_id}", response_model=MatchRead)
def read_match(match_id: int, session: Session = Depends(get_session)):
    return _read(session, _match_or_404(session, match_id))


@router.patch("/matches/{match_id}", response_model=MatchRead)
def update_match(match_id: int, data: MatchUpdate, session: Session = Depends(get_session)):
    match = _match_or_404(session, match_id)
    changes = data.model_dump(exclude_unset=True)
    if "competition_name" in changes:
        comp = _get_or_create_competition(session, (changes.pop("competition_name") or "").strip())
        match.competition_id = comp.id if comp else None
    if "goal_rois" in changes:
        rois = changes.pop("goal_rois")
        match.goal_rois = json.dumps([{k: round(r[k], 4) for k in "xywh"} for r in rois]) if rois else None
    if "start_offset" in changes:
        match.start_source = "manual" if changes["start_offset"] is not None else None
    for key, value in changes.items():
        setattr(match, key, value)
    session.add(match)
    session.commit()
    session.refresh(match)
    return _read(session, match)


@router.delete("/matches/{match_id}", status_code=204)
def delete_match(match_id: int, session: Session = Depends(get_session)):
    match = _match_or_404(session, match_id)
    for action in _actions(session, match_id):
        session.delete(action)
    if match.video_path:
        Path(match.video_path).unlink(missing_ok=True)
    session.delete(match)
    session.commit()


# ---------- video ----------

async def save_video(session: Session, match: Match, file: UploadFile) -> None:
    """Stream an uploaded video to disk in chunks (never all in memory) and attach it to the match."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in VIDEO_TYPES:
        raise HTTPException(415, f"Unsupported file type '{ext}'. Use one of: {', '.join(VIDEO_TYPES)}")

    dest = VIDEO_DIR / f"match{match.id}_{uuid.uuid4().hex[:8]}{ext}"
    size = 0
    try:
        with dest.open("wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > MAX_VIDEO_BYTES:
                    raise HTTPException(413, "Video is larger than 4 GB. Trim or compress it first.")
                out.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "Uploaded file is empty")

    if match.video_path:  # replacing an old video
        Path(match.video_path).unlink(missing_ok=True)
    match.video_path = str(dest)
    match.video_original_name = Path(file.filename).name
    session.add(match)
    session.commit()
    session.refresh(match)
    autopilot.enqueue(match.id)  # analysis starts by itself; nobody has to press anything
    session.refresh(match)


@router.post("/matches/{match_id}/video", response_model=MatchRead)
async def upload_video(match_id: int, file: UploadFile, session: Session = Depends(get_session)):
    match = _match_or_404(session, match_id)
    await save_video(session, match, file)
    return _read(session, match)


@router.get("/matches/{match_id}/video")
def stream_video(match_id: int, session: Session = Depends(get_session)):
    match = _match_or_404(session, match_id)
    if not match.video_path or not Path(match.video_path).exists():
        raise HTTPException(404, "No video uploaded for this match")
    path = Path(match.video_path)
    # FileResponse handles HTTP Range requests, which browsers need for seeking.
    return FileResponse(path, media_type=VIDEO_TYPES.get(path.suffix.lower(), "application/octet-stream"))


# ---------- actions ----------

def _validate_event_type(match: Match, event_type: str) -> None:
    if not _season_for(match).event_type(event_type):
        raise HTTPException(422, f"'{event_type}' is not an action type in season {match.season_key}")


@router.get("/matches/{match_id}/actions", response_model=list[MatchAction])
def list_actions(match_id: int, session: Session = Depends(get_session)):
    _match_or_404(session, match_id)
    return _actions(session, match_id)


@router.post("/matches/{match_id}/actions", response_model=MatchAction, status_code=201)
def create_action(match_id: int, data: ActionCreate, session: Session = Depends(get_session)):
    match = _match_or_404(session, match_id)
    _validate_event_type(match, data.event_type)
    action = MatchAction(match_id=match_id, event_type=data.event_type,
                         video_time=round(data.video_time, 3), note=data.note,
                         source="manual", confirmed=True)
    session.add(action)
    session.commit()
    session.refresh(action)
    return action


@router.patch("/actions/{action_id}", response_model=MatchAction)
def update_action(action_id: int, data: ActionUpdate, session: Session = Depends(get_session)):
    action = session.get(MatchAction, action_id)
    if not action:
        raise HTTPException(404, "Action not found")
    changes = data.model_dump(exclude_unset=True)
    if "event_type" in changes:
        _validate_event_type(session.get(Match, action.match_id), changes["event_type"])
    for key, value in changes.items():
        setattr(action, key, value)
    if ({"event_type", "video_time"} & changes.keys() or changes.get("confirmed")) and action.source != "manual":
        action.source, action.confirmed = "manual", True  # a person has now made this decision
    session.add(action)
    session.commit()
    session.refresh(action)
    return action


@router.delete("/actions/{action_id}", status_code=204)
def delete_action(action_id: int, session: Session = Depends(get_session)):
    action = session.get(MatchAction, action_id)
    if not action:
        raise HTTPException(404, "Action not found")
    session.delete(action)
    session.commit()


# ---------- stats & export ----------

@router.get("/matches/{match_id}/stats")
def match_stats(match_id: int, session: Session = Depends(get_session)):
    return _stats(session, _match_or_404(session, match_id))


def _export_rows(session: Session, match: Match) -> list[dict]:
    season = _season_for(match)
    info = _read(session, match)
    offset = match.start_offset or 0.0
    rows = []
    for a in _actions(session, match.id):
        et = season.event_type(a.event_type)
        mt = a.video_time - offset
        rows.append({
            "match_id": match.id, "team_number": info.team_number,
            "competition": info.competition_name or "", "match": info.match_label,
            "alliance": info.alliance, "action": a.event_type, "action_label": et.label if et else "",
            "video_time_s": a.video_time, "match_time_s": round(mt, 3),
            "period": period_of(mt, season), "source": a.source, "confirmed": a.confirmed,
            "note": a.note or "",
        })
    return rows


@router.get("/matches/{match_id}/export.csv")
def export_csv(match_id: int, session: Session = Depends(get_session)):
    match = _match_or_404(session, match_id)
    rows = _export_rows(session, match)
    buf = io.StringIO()
    fields = list(rows[0].keys()) if rows else ["match_id"]
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    name = f"match{match_id}_actions.csv"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/matches/{match_id}/export.json")
def export_json(match_id: int, session: Session = Depends(get_session)):
    match = _match_or_404(session, match_id)
    return {"match": _read(session, match), "actions": _export_rows(session, match),
            "stats": _stats(session, match)}


@router.get("/export/all.json")
def export_all(session: Session = Depends(get_session)):
    """Everything in the database, so a team always owns its data."""
    matches = list(session.exec(select(Match).order_by(Match.created_at)))
    return {
        "teams": list(session.exec(select(Team))),
        "competitions": list(session.exec(select(Competition))),
        "matches": [{"match": _read(session, m), "actions": _export_rows(session, m)} for m in matches],
    }


# ---------- teams ----------

@router.get("/teams")
def list_teams(session: Session = Depends(get_session)):
    rows = session.exec(
        select(Team.number, Team.name, func.count(Match.id))
        .join(Match, Match.team_id == Team.id, isouter=True)
        .group_by(Team.id).order_by(Team.number)
    )
    return [{"number": n, "name": name, "match_count": c} for n, name, c in rows]


@router.get("/teams/{number}/summary")
def team_summary(number: int, session: Session = Depends(get_session)):
    team = session.exec(select(Team).where(Team.number == number)).first()
    if not team:
        raise HTTPException(404, "Team not found")
    matches = list(session.exec(select(Match).where(Match.team_id == team.id).order_by(Match.created_at)))
    per_match = []
    for m in matches:
        s = _stats(session, m)
        info = _read(session, m)
        per_match.append({
            "match_id": m.id, "match_label": m.match_label, "competition": info.competition_name,
            "tag_count": s["tag_count"], "attempts": s["overall"]["attempts"],
            "scored": s["overall"]["scored"], "success_rate": s["overall"]["success_rate"],
            "auto_scored": s["by_period"].get("auto", {}).get("scored"),
            "teleop_scored": s["by_period"].get("teleop", {}).get("scored"),
            "median_cycle_s": s["by_period"].get("teleop", {}).get("median_cycle_s"),
            "idle_total_s": s["idle_total_s"],
        })
    tagged = [p for p in per_match if p["tag_count"] > 0]
    return {
        "team": {"number": team.number, "name": team.name},
        "matches": per_match,
        "consistency": {
            "scored": consistency([p["scored"] for p in tagged]),
            "success_rate": consistency([p["success_rate"] for p in tagged]),
            "median_cycle_s": consistency([p["median_cycle_s"] for p in tagged]),
        },
    }
