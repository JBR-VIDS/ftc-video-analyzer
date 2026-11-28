"""AI score detection inside the app.

The trained model is a single .onnx file (made by ml/train.py) with its settings embedded.
Running it needs onnxruntime + OpenCV + numpy, which are small enough to ship in the desktop
app. Training needs PyTorch and lives in ml/, outside the app.

Everything the model finds is saved as source="auto", confirmed=False. Unconfirmed tags never
count in stats until a person confirms them.
"""
import json
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from sqlmodel import Session, select

from .db import DATA_DIR, get_session
from .models import Match, MatchAction
from .seasons import get_season

router = APIRouter(prefix="/api")

MODEL_DIR = DATA_DIR / "models"
MODEL_PATH = MODEL_DIR / "score_detector.onnx"
META_KEY = "ftc_meta"
TARGET_MATCHES = 20
TARGET_SCORES = 300
MACHINE_SOURCES = ("auto", "scoreboard")  # tags made by the app, waiting for a person
_cache: dict = {}


def _deps():
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except ImportError as exc:
        raise HTTPException(503, f"AI detection isn't installed in this copy of the app ({exc.name} missing). "
                                 "Run: pip install -r backend/requirements.txt") from exc


def read_model(path: Path):
    """Load an ONNX model and its embedded settings. Raises ValueError if it isn't ours."""
    import onnxruntime as ort

    session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    raw = session.get_modelmeta().custom_metadata_map.get(META_KEY)
    if not raw:
        raise ValueError("This .onnx file wasn't made by ml/train.py (no FTC settings inside).")
    meta = json.loads(raw)
    for key in ("threshold", "sample_fps", "size", "window", "stride", "event_type"):
        if key not in meta:
            raise ValueError(f"Model settings are missing '{key}'.")
    return session, meta


def load_model():
    if not MODEL_PATH.exists():
        return None, None
    mtime = MODEL_PATH.stat().st_mtime
    if _cache.get("mtime") != mtime:
        _cache.update(zip(("session", "meta"), read_model(MODEL_PATH)), mtime=mtime)
    return _cache["session"], _cache["meta"]


def _readiness(session: Session) -> dict:
    matches = list(session.exec(select(Match)))
    ready = [m for m in matches if m.training_ready and m.goal_rois and m.video_path and m.start_offset is not None]
    ready_ids = {m.id for m in ready}
    scores = 0
    if ready_ids:
        scores = len(list(session.exec(select(MatchAction).where(
            MatchAction.match_id.in_(ready_ids), MatchAction.event_type == "score",
            MatchAction.confirmed == True))))  # noqa: E712
    return {
        "ready_matches": len(ready), "score_tags": scores,
        "matches_with_goal": sum(1 for m in matches if m.goal_rois),
        "target_matches": TARGET_MATCHES, "target_scores": TARGET_SCORES,
    }


@router.get("/ai/status")
def ai_status(session: Session = Depends(get_session)):
    status = {"installed": False, "meta": None, "error": None, "model_path": str(MODEL_PATH),
              "readiness": _readiness(session)}
    try:
        _deps()
        _, meta = load_model()
        status.update(installed=meta is not None, meta=meta)
    except HTTPException as exc:
        status["error"] = exc.detail
    except Exception as exc:  # broken model file
        status["error"] = f"Model file couldn't be loaded: {exc}"
    return status


@router.post("/ai/model")
async def upload_model(file: UploadFile):
    _deps()
    if not (file.filename or "").lower().endswith(".onnx"):
        raise HTTPException(415, "Upload the .onnx file that ml/train.py produced.")
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MODEL_DIR / "upload.tmp"
    tmp.write_bytes(await file.read())
    try:
        _, meta = read_model(tmp)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise HTTPException(422, f"Not a usable model: {exc}") from exc
    tmp.replace(MODEL_PATH)
    _cache.clear()
    return {"installed": True, "meta": meta}


@router.delete("/ai/model", status_code=204)
def remove_model():
    MODEL_PATH.unlink(missing_ok=True)
    _cache.clear()


def detect_scores(video_path: str, rois: list[dict], session_ort, meta: dict) -> list[tuple[float, float]]:
    """Run the model over each goal box. Returns [(video_time, confidence)], human-tag convention."""
    import numpy as np

    from .vision import Roi, make_windows, pick_events, read_roi_frames

    events: list[tuple[float, float]] = []
    input_name = session_ort.get_inputs()[0].name
    for r in rois:
        frames, times = read_roi_frames(video_path, Roi(**r), meta["sample_fps"], meta["size"])
        clips, centers = make_windows(frames, times, meta["window"], meta["stride"])
        if not len(clips):
            continue
        probs = np.concatenate([
            session_ort.run(None, {input_name: clips[i:i + 64]})[0].reshape(-1)
            for i in range(0, len(clips), 64)
        ])
        events += pick_events(centers, probs, meta["threshold"], meta.get("min_gap", 1.0))
    # Shift from "ball goes in" to when a person would have pressed the key, so auto tags
    # line up with hand tags, then merge duplicates found in overlapping goal boxes.
    shift = meta.get("reaction", 0.25)
    merged: list[tuple[float, float]] = []
    for t, p in sorted(events):
        if merged and t - merged[-1][0] < meta.get("min_gap", 1.0):
            if p > merged[-1][1]:
                merged[-1] = (t, p)
            continue
        merged.append((t, p))
    return [(round(t + shift, 3), round(p, 3)) for t, p in merged]


@router.post("/matches/{match_id}/detect")
def run_detection(match_id: int, session: Session = Depends(get_session)):
    _deps()
    match = session.get(Match, match_id)
    if not match:
        raise HTTPException(404, "Match not found")
    if not match.video_path or not Path(match.video_path).exists():
        raise HTTPException(409, "Upload the match video first.")
    if not match.goal_rois:
        raise HTTPException(409, "Mark the goal on the video first, so the model knows where to look.")
    try:
        ort_session, meta = load_model()
    except Exception as exc:
        raise HTTPException(500, f"Model file couldn't be loaded: {exc}") from exc
    if ort_session is None:
        raise HTTPException(409, "No AI model installed yet. See the AI page.")
    season = get_season(match.season_key)
    if not season or not season.event_type(meta["event_type"]):
        raise HTTPException(409, f"This match's season has no '{meta['event_type']}' action for the model to create.")

    started = time.time()
    events = detect_scores(match.video_path, json.loads(match.goal_rois), ort_session, meta)

    # Re-running replaces earlier unconfirmed guesses; confirmed ones are a person's decision and stay.
    old = session.exec(select(MatchAction).where(
        MatchAction.match_id == match_id, MatchAction.source == "auto", MatchAction.confirmed == False))  # noqa: E712
    for a in old:
        session.delete(a)
    existing = list(session.exec(select(MatchAction).where(
        MatchAction.match_id == match_id, MatchAction.event_type == meta["event_type"])))
    created = 0
    for t, p in events:
        # Skip anything a person already tagged (or confirmed) within a second.
        if any(abs(a.video_time - t) < 1.0 for a in existing):
            continue
        session.add(MatchAction(match_id=match_id, event_type=meta["event_type"], video_time=t,
                                source="auto", confidence=p, confirmed=False))
        created += 1
    session.commit()
    return {"created": created, "found": len(events), "seconds": round(time.time() - started, 1),
            "threshold": meta["threshold"], "synthetic_model": bool(meta.get("synthetic"))}


@router.post("/matches/{match_id}/auto/confirm-all")
def confirm_all(match_id: int, session: Session = Depends(get_session)):
    rows = list(session.exec(select(MatchAction).where(
        MatchAction.match_id == match_id, MatchAction.source.in_(MACHINE_SOURCES),
        MatchAction.confirmed == False)))  # noqa: E712
    for a in rows:
        a.confirmed = True
        session.add(a)
    session.commit()
    return {"confirmed": len(rows)}


@router.delete("/matches/{match_id}/auto/pending")
def reject_pending(match_id: int, session: Session = Depends(get_session)) -> Optional[dict]:
    rows = list(session.exec(select(MatchAction).where(
        MatchAction.match_id == match_id, MatchAction.source.in_(MACHINE_SOURCES),
        MatchAction.confirmed == False)))  # noqa: E712
    for a in rows:
        session.delete(a)
    session.commit()
    return {"removed": len(rows)}
