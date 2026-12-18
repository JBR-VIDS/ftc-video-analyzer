"""Automatic analysis: when a video lands (from the phone or an upload), analyze it with no human steps.

Stages, each safe to skip when its inputs aren't available:
  1. check   - can the video be decoded? Convert odd phone formats if not.
  2. official - look the match up on FTCScout (alliances, partners, official scores).
  3. timing  - match start from the field clock in the video, the buzzers in the audio and the official
               start time (fallback: when things start moving); then field activity (heatmap, quiet stretches).
  4. scores  - livestream scoreboard (alliance totals), or the trained goal model, if installed.
  5. save    - results + tags, status "done". Anything that fails is recorded, never silent.

Honesty rules: tags from the AI model are counted automatically only when the model is
confident AND wasn't trained purely on synthetic data; a person's earlier decisions are never
overwritten; every result carries a `warnings` list that the UI shows.
"""
import json
import os
import queue
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from datetime import timezone

from . import clock, media, motion, official, timing
from .metrics import info_metrics, official_metrics, video_metrics
from .stats import TaggedAction, compute_match_stats
from .db import engine, get_session
from .models import Competition, Match, MatchAction, Team
from .seasons import get_season

router = APIRouter(prefix="/api")

ANALYSIS_VERSION = 1
_queue: "queue.Queue[int]" = queue.Queue()
_worker: Optional[threading.Thread] = None
_stop = threading.Event()


# ---------- queue / worker ----------

def enqueue(match_id: int) -> None:
    """Mark a match for analysis and wake the worker. Cheap; safe to call from request handlers."""
    with Session(engine) as session:
        match = session.get(Match, match_id)
        if not match or not match.video_path:
            return
        if match.analysis_status == "running":
            return  # already in progress
        match.analysis_status, match.analysis_stage, match.analysis_error = "queued", "waiting", None
        session.add(match)
        session.commit()
    _queue.put(match_id)


def start_worker() -> None:
    """Start the background thread (once) and pick up anything an earlier run left unfinished."""
    global _worker
    if os.environ.get("FTC_NO_WORKER") == "1" or (_worker and _worker.is_alive()):
        return
    _stop.clear()
    with Session(engine) as session:
        for m in session.exec(select(Match).where(Match.analysis_status.in_(("queued", "running")))):
            _queue.put(m.id)
    _worker = threading.Thread(target=_loop, name="autopilot", daemon=True)
    _worker.start()


def stop_worker() -> None:
    _stop.set()
    _queue.put(-1)


def _loop() -> None:
    while not _stop.is_set():
        match_id = _queue.get()
        if match_id < 0 or _stop.is_set():
            return
        run_pipeline(match_id)


# ---------- the pipeline ----------

LIVE: dict[int, dict] = {}  # match id -> what the analyzer is doing right now (in memory; the UI polls it)


class _Progress:
    def __init__(self, match_id: int):
        self.match_id = match_id
        LIVE[match_id] = {"stage": "starting", "progress": 0.0, "clock": None, "red": None, "blue": None,
                          "video_t": 0.0, "log": [], "updated": time.time()}

    def live(self, **kw) -> None:
        d = LIVE.setdefault(self.match_id, {"log": []})
        d.update(kw, updated=time.time())

    def sample(self, s: dict) -> None:
        """Called for every second of video the clock/scoreboard reader looks at."""
        bar = s.get("bar") or {}
        upd = {"video_t": s["t"]}
        if s.get("progress") is not None:
            upd["progress"] = round(min(1.0, s["progress"]), 3)
        if s.get("clock") is not None:
            upd["clock"] = s["clock"]
        for side in ("red", "blue"):
            if bar.get(side) is not None:
                upd[side] = bar[side]
        self.live(**upd)

    def stage(self, name: str) -> None:
        d = LIVE.setdefault(self.match_id, {"log": []})
        d.setdefault("log", []).append(name)
        d.update(stage=name, updated=time.time())
        with Session(engine) as session:
            m = session.get(Match, self.match_id)
            m.analysis_stage = name
            session.add(m)
            session.commit()


def run_pipeline(match_id: int) -> dict:
    """Analyze one match start to finish. Never raises: failures are stored on the match."""
    progress = _Progress(match_id)
    with Session(engine) as session:
        match = session.get(Match, match_id)
        if not match or not match.video_path or not Path(match.video_path).exists():
            return {}
        match.analysis_status, match.analysis_error = "running", None
        session.add(match)
        session.commit()
    result = {"version": ANALYSIS_VERSION, "warnings": [],
              "started_at": datetime.now(timezone.utc).isoformat()}
    try:
        with Session(engine) as session:
            _analyze(session, session.get(Match, match_id), result, progress)
            m = session.get(Match, match_id)
            m.analysis_status, m.analysis_stage, m.analysis_error = "done", "finished", None
            result["finished_at"] = datetime.now(timezone.utc).isoformat()
            m.analysis_json = json.dumps(result)
            session.add(m)
            session.commit()
    except Exception as exc:  # recorded for the user; the app keeps running
        with Session(engine) as session:
            m = session.get(Match, match_id)
            m.analysis_status = "failed"
            m.analysis_error = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else f"{type(exc).__name__}: {exc}"
            result["traceback"] = traceback.format_exc()[-2000:]
            m.analysis_json = json.dumps(result)
            session.add(m)
            session.commit()
    return result


def _get_or_create_competition(session: Session, name: str) -> Competition:
    comp = session.exec(select(Competition).where(Competition.name == name)).first()
    if not comp:
        comp = Competition(name=name)
        session.add(comp)
        session.commit()
        session.refresh(comp)
    return comp


AUTO_LABELS = {"", "auto", "?", "new"}


def _official_stage(session: Session, match: Match, season, duration: float, result: dict):
    """Find the official match, then fix up what it tells us: label, alliance, event, when it was played.
    Used by the full pipeline and by `refresh_official` (re-try later when the laptop is online)."""
    warnings = result["warnings"]
    rec_start, rec_how = (match.recorded_at.replace(tzinfo=timezone.utc) if match.recorded_at and match.recorded_at.tzinfo is None
                          else match.recorded_at), "phone app"
    if rec_start is None:
        rec_start, rec_how = media.recording_start(match.video_path, match.video_original_name, duration)
    team = session.get(Team, match.team_id)
    off = official.lookup(team.number, match.match_label, season.ftcscout_season, rec_start, duration,
                          comp_name(session, match))
    if rec_start:
        off["recording_start"] = {"utc": rec_start.isoformat(), "from": rec_how}
    result["official"] = off
    warnings[:] = [w for w in warnings if not w.startswith(("You entered", "No match started", "Couldn't find match"))]  # in place
    warnings.extend(off.get("warnings", []))
    if off["status"] == "found":
        if not match.competition_id:  # name the event for the user
            match.competition_id = _get_or_create_competition(session, off["event"]["name"]).id
        if match.match_label.strip().lower() in AUTO_LABELS:
            match.match_label = off["match"]["description"].replace("-", "")
        match.event_code, match.official_desc = off["event"]["code"], off["match"]["description"]
        started = official._t(off["match"].get("actual_start"))
        match.played_at = started  # timezone-aware (UTC): SQLModel insists
        if off["alliance"] != match.alliance:
            if match.import_key is None:  # only worth mentioning if a person entered it
                warnings.append(f"You entered {match.alliance} alliance, but the official result has this team on "
                                          f"{off['alliance']}: corrected.")
            match.alliance = off["alliance"]
        session.add(match)
        session.commit()
    return rec_start


def refresh_official(match_id: int) -> None:
    """Only the official lookup (seconds, not minutes). Run when the laptop comes back online."""
    with Session(engine) as session:
        match = session.get(Match, match_id)
        season = get_season(match.season_key) if match else None
        if not match or not season or not match.analysis_json:
            return
        result = json.loads(match.analysis_json)
        _official_stage(session, match, season, (result.get("video") or {}).get("duration") or 0, result)
        _finish_metrics(session, match, season, result)
        match.analysis_json = json.dumps(result)
        session.add(match)
        session.commit()


def _finish_metrics(session: Session, match: Match, season, result: dict) -> None:
    """Flatten everything known about this match into one metrics record (see metrics.py)."""
    tags = [TaggedAction(a.event_type, a.video_time, a.confirmed, a.source)
            for a in session.exec(select(MatchAction).where(MatchAction.match_id == match.id))]
    tag_stats = compute_match_stats(tags, season, match.start_offset) if tags else None
    flat = {**info_metrics(result), **video_metrics(result, season, tag_stats)}
    off = result.get("official") or {}
    if off.get("status") == "found" and off.get("scores"):
        row = {"alliance": off["alliance"], "match": {"scores": off["scores"]}}
        flat.update(official_metrics(row))
    match.metrics_json = json.dumps(flat)
    result["metrics"] = flat


def comp_name(session: Session, match: Match) -> Optional[str]:
    comp = session.get(Competition, match.competition_id) if match.competition_id else None
    return comp.name if comp else None


def _analyze(session: Session, match: Match, result: dict, progress: _Progress) -> None:
    season = get_season(match.season_key)
    if not season:
        raise RuntimeError(f"Season config '{match.season_key}' is missing.")
    warnings = result["warnings"]

    # 1. check the video
    progress.stage("checking video")
    try:
        info = media.probe(match.video_path)
    except ValueError:
        converted = str(Path(match.video_path).with_suffix(".h264.mp4"))
        if not media.transcode_to_h264(match.video_path, converted):
            raise ValueError("This video format can't be read, and converting it failed. Re-record, or convert "
                             "it to H.264 MP4.")
        Path(match.video_path).unlink(missing_ok=True)
        match.video_path = converted
        session.add(match)
        session.commit()
        info = media.probe(converted)
        info["converted"] = True
    result["video"] = info
    if info["duration"] < season.match_length * 0.5:
        warnings.append(f"The video is only {info['duration']:.0f}s long but a match is {season.match_length:.0f}s: "
                        "was recording stopped early?")
    if match.camera_moved:
        warnings.append("The phone moved while recording, so position-based results are less reliable.")

    # 2. which official match is this? (also gives a third estimate of the start time)
    progress.stage("looking up the official result")
    rec_start = _official_stage(session, match, season, info["duration"], result)
    off = result["official"]

    # 3. timing. Several independent clues, best first; a person's setting always wins.
    progress.stage("finding match start (reading the on-screen clock)")
    keep_manual = match.start_source == "manual" and match.start_offset is not None
    timing_result: dict = {"method": "manual" if keep_manual else None, "estimates": []}
    est = timing_result["estimates"]
    screen = None  # clock + scoreboard-bar readings from the phone video
    if not keep_manual:
        periods = {p.key: p for p in season.periods}
        auto_p, tele_p = periods.get("auto"), periods.get("teleop")
        if clock.ocr_available() and auto_p and tele_p:
            screen = clock.read_screen(match.video_path, on_sample=progress.sample)
            fit = clock.fit_clock(screen["clock"], auto_p.end - auto_p.start,
                                  tele_p.end - tele_p.start, tele_p.start)
            if fit and fit["confidence"] >= 0.25:
                est.append({"method": "clock", "start": fit["start"], "confidence": fit["confidence"], "detail": fit})
        audio = media.extract_audio(match.video_path)
        if audio is not None and len(season.sound_cues) >= 2:
            found = timing.timing_from_audio(audio, media.AUDIO_RATE, season.sound_cues)
            if found:
                est.append({"method": "audio", "start": found["start"], "confidence": found["confidence"], "detail": found})
        o_start = official.start_from_official(off, rec_start)
        if o_start is not None and -5 < o_start < info["duration"]:
            est.append({"method": "official", "start": o_start, "confidence": 0.5,
                        "detail": {"note": "official start time minus the recording start, plus the usual scorekeeper lag"}})
        if est:
            best = est[0]  # list order is the priority order
            timing_result.update(method=best["method"], start=best["start"], confidence=best["confidence"])
            others = [e for e in est[1:] if abs(e["start"] - best["start"]) > 2.0]
            if others:
                warnings.append("Match-start estimates disagree: " + ", ".join(f"{e['method']} says {e['start']:.1f}s" for e in [best] + others)
                                + ". Check the start.")
            elif len(est) > 1:
                timing_result["agreeing_methods"] = len(est)
    result["timing"] = timing_result

    # 3. field activity (needs a start only for the match-window numbers)
    progress.stage("measuring field activity")
    start = match.start_offset if keep_manual else timing_result.get("start")
    activity = motion.analyze_motion(match.video_path, start, season.match_length, info["fps"])
    if start is None:
        guess = timing.start_from_motion(activity["activity"], activity["step_s"], activity["quiet_level"])
        if guess is not None:
            start = guess
            timing_result.update(method="motion", start=guess, confidence=0.3)
            warnings.append("Match start came from when the robots started moving (no readable clock, field sounds or "
                            "official match found). Check period boundaries.")
            motion.apply_start(activity, guess, season.match_length)
        else:
            warnings.append("Couldn't find the match start. Times are shown from the start of the video.")
    elif timing_result["method"] in ("audio", "official") and timing_result.get("agreeing_methods", 1) < 2:
        warnings.append(f"Match start rests on one clue ({timing_result['method']}) with nothing to confirm it: verify it.")
    result["activity"] = activity
    cam = activity.get("camera", {})
    if not cam.get("steady", True):
        warnings.append(f"The camera was moving in {cam['moving_pct']:.0%} of the video (handheld?): where-things-moved results are approximate.")
    if match.camera_moved is None and cam:
        match.camera_moved = not cam["steady"]
        match.moved_seconds = round(cam["moving_pct"] * info["duration"], 1)
    if start is not None and not keep_manual:
        match.start_offset = start
        match.start_source = timing_result["method"]
        session.add(match)
        session.commit()
    result["timing"] = timing_result

    # 4. scores
    progress.stage("detecting scores")
    result["scores"] = _detect_scores(session, match, season, start, info, warnings, screen)
    _reconcile(result, warnings)
    _finish_metrics(session, match, season, result)
    session.add(match)
    session.commit()


def _reconcile(result: dict, warnings: list) -> None:
    """Check what the video says against the official result, and say so either way."""
    off, scores = result.get("official") or {}, result.get("scores") or {}
    if off.get("status") != "found" or not off.get("scores"):
        return
    if scores.get("source") == "scorebar":
        checks = {}
        for side in ("red", "blue"):
            seen, truth = scores["alliance_scores"][side].get("final"), off["scores"][side]["totalPoints"]
            checks[side] = {"video": seen, "official": truth, "match": seen == truth,
                            "consistent": seen is not None and truth is not None and seen <= truth}
            sc = off["scores"][side]
            ae = scores["alliance_scores"][side].get("at_auto_end")
            if ae is not None and sc.get("autoPoints") is not None:
                checks[side]["auto_video"], checks[side]["auto_official"] = ae, sc["autoPoints"]
        scores["vs_official"] = checks
        return
    if scores.get("source") == "scoreboard":
        checks = {}
        for side in ("red", "blue"):
            seen, truth = scores["alliance_scores"][side].get("final"), off["scores"][side]["totalPoints"]
            checks[side] = {"video": seen, "official": truth, "match": seen == truth}
        scores["vs_official"] = checks
        if not all(c["match"] for c in checks.values()):
            warnings.append("Final scores read from the video differ from the official scores (on-screen scores can include "
                            "penalties added later, or be misread).")


def _vision_check(match: Match, screen: dict, summary: dict, start: Optional[float], warnings: list) -> Optional[list]:
    """If an Anthropic key is saved, have Claude read the scoreboard at two moments (end of auto, the last reading)
    and compare with OCR. Only small crops of the screen are sent."""
    from . import claude_vision as vision

    bar, box = screen.get("bar") or [], screen.get("box")
    if not box or not bar or not vision.available():
        return None
    try:
        late = [b for b in bar if b.get("red") is not None and b.get("blue") is not None]
        pick = []
        if late:
            pick.append(late[-1])
            if start is not None:
                auto = [b for b in late if 0 < b["t"] - start <= 30]
                if auto:
                    pick.insert(0, auto[-1])
        ocr = {b["t"]: (b["red"], b["blue"]) for b in pick}
        result = vision.verify(match.video_path, box, sorted(ocr), ocr)
    except Exception as exc:  # never let an optional check break the analysis
        warnings.append(f"Claude vision check failed: {exc}")
        return None
    bad = [r for r in result if not r["agree"]]
    if bad:
        warnings.append("Claude read the scoreboard differently from the on-screen OCR at "
                        + ", ".join(f"{r['t']}s" for r in bad) + ". Check the scores.")
    return result


def _detect_scores(session: Session, match: Match, season, start: Optional[float], info: dict, warnings: list,
                   screen: Optional[dict] = None) -> dict:
    from . import detect, scoreboard

    # Livestream recordings carry the official score on screen: read it (alliance totals).
    try:
        if scoreboard.looks_like_livestream(match.video_path):
            rows = scoreboard.read_overlay(match.video_path)
            sides = {}
            for side in ("red", "blue"):
                changes, rate = scoreboard.score_changes(rows, side)
                finals = [c["to"] for c in changes]
                sides[side] = {"changes": changes, "read_rate": round(rate, 2),
                               "final": finals[-1] if finals else None}
            return {"source": "scoreboard", "alliance_scores": sides,
                    "note": "Alliance totals read from the on-screen scoreboard. They aren't credited to one robot."}
    except Exception as exc:
        warnings.append(f"Scoreboard reading failed: {exc}")

    # Phone footage that shows the field scoreboard: read the live alliance scores off it.
    if screen and screen.get("bar"):
        from . import scorebar
        summary = scorebar.summarize(screen["bar"], start)
        if summary["red"]["last"] is not None or summary["blue"]["last"] is not None:
            check = _vision_check(match, screen, summary, start, warnings)
            return {"source": "scorebar", "summary": summary, "vision_check": check,
                    "alliance_scores": {s: {"final": summary[s]["last"], "at_auto_end": summary[s].get("at_auto_end")}
                                        for s in ("red", "blue")},
                    "note": "Alliance scores read off the field scoreboard in the video. Not credited to one robot, and "
                            "this is the live score at the buzzer, so it is normally BELOW the official total, which adds end-of-match scoring and penalties."}

    # Phone footage: the trained goal model, if there is one.
    try:
        ort_session, meta = detect.load_model()
    except Exception as exc:
        return {"source": "none", "reason": f"The installed AI model couldn't be loaded: {exc}"}
    if ort_session is None:
        return {"source": "none", "reason": "No scoring model is installed yet. Match timing and robot activity "
                                            "were analyzed; counting scores from phone video needs a model "
                                            "trained on tagged matches (AI detection page)."}
    rois = json.loads(match.goal_rois) if match.goal_rois else [g.model_dump() for g in season.default_goals]
    if not rois:
        return {"source": "none", "reason": "The season config has no default goal position, and none was marked "
                                            "on this video."}
    if match.camera_moved:
        return {"source": "none", "reason": "The phone moved, so the goal isn't where the model expects."}
    if not season.event_type(meta["event_type"]):
        return {"source": "none", "reason": f"This season has no '{meta['event_type']}' action."}

    found = detect.detect_scores(match.video_path, rois, ort_session, meta)
    synthetic = bool(meta.get("synthetic"))
    accept_at = max(season.auto_accept_confidence, float(meta["threshold"]))

    # Only machine tags this pipeline made are replaced; a person's own tags and decisions stay.
    for a in session.exec(select(MatchAction).where(
            MatchAction.match_id == match.id,
            ((MatchAction.source == "autopilot") | ((MatchAction.source == "auto") & (MatchAction.confirmed == False))))):  # noqa: E712
        session.delete(a)
    existing = list(session.exec(select(MatchAction).where(
        MatchAction.match_id == match.id, MatchAction.event_type == meta["event_type"])))
    accepted = suggested = 0
    for t, p in found:
        if any(abs(a.video_time - t) < 1.0 for a in existing):
            continue
        sure = p >= accept_at and not synthetic
        session.add(MatchAction(match_id=match.id, event_type=meta["event_type"], video_time=t, confidence=p,
                                source="autopilot" if sure else "auto", confirmed=sure))
        accepted += sure
        suggested += not sure
    session.commit()
    if synthetic:
        warnings.append("The installed model was trained on synthetic data only: its detections are suggestions "
                        "and were NOT counted.")
    return {"source": "model", "found": len(found), "accepted": accepted, "suggested_only": suggested,
            "accept_confidence": accept_at, "synthetic_model": synthetic}


# ---------- routes ----------

@router.get("/matches/{match_id}/live")
def live_view(match_id: int, session: Session = Depends(get_session)):
    """What the analyzer is looking at right now: stage, % of video read, the clock and scores it just saw."""
    match = session.get(Match, match_id)
    if not match:
        raise HTTPException(404, "Match not found")
    live = dict(LIVE.get(match_id) or {})
    return {"status": match.analysis_status, "live": live or None}


@router.get("/matches/{match_id}/analysis")
def read_analysis(match_id: int, session: Session = Depends(get_session)):
    match = session.get(Match, match_id)
    if not match:
        raise HTTPException(404, "Match not found")
    result = json.loads(match.analysis_json) if match.analysis_json else None
    if result:
        result.pop("traceback", None)
    return {"status": match.analysis_status, "stage": match.analysis_stage, "error": match.analysis_error,
            "start_source": match.start_source, "result": result}


@router.post("/matches/{match_id}/analyze", status_code=202)
def rerun_analysis(match_id: int, session: Session = Depends(get_session)):
    match = session.get(Match, match_id)
    if not match:
        raise HTTPException(404, "Match not found")
    if not match.video_path or not Path(match.video_path).exists():
        raise HTTPException(409, "Upload the match video first.")
    enqueue(match_id)
    return {"queued": True}


@router.get("/analysis/queue")
def queue_status(session: Session = Depends(get_session)):
    rows = session.exec(select(Match.analysis_status)).all()
    return {s: sum(1 for r in rows if r == s) for s in ("queued", "running", "done", "failed")}
