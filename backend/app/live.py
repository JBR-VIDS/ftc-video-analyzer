"""Analyze while the match is being filmed.

A phone (or the simulator in tools/simulate_live.py) POSTs a JPEG of the field about once a second. Each frame goes
through the same clock + scoreboard readers the offline pipeline uses; the result updates the live view and a running
score staircase (so a misread can't make the scoreboard jump around). When the match ends, /finish returns the summary.
The finished video is still uploaded afterwards and gets the full, more careful offline analysis."""
import threading
import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from sqlmodel import Session

from . import autopilot, clock, scorebar
from .db import engine
from .models import Match

router = APIRouter(prefix="/api/live", tags=["live"])

_sessions: dict[int, dict] = {}
_lock = threading.Lock()
MAX_FRAME_BYTES = 6_000_000


def _new() -> dict:
    return {"hint": None, "scale": 1.0, "bar": [], "clock": [], "busy": threading.Lock(), "frames": 0, "skipped": 0,
            "started": time.time(), "red_tl": [], "blue_tl": []}


def analyze_frame(frame, state: dict) -> dict:
    """Read the clock and scoreboard from one BGR frame. Updates state['hint']. Returns {clock, bar}."""
    import cv2

    engine_ = clock._engine()
    h, w = frame.shape[:2]
    scale = w / clock.WORK_W
    small = cv2.resize(frame, (clock.WORK_W, max(1, int(h / scale))), interpolation=cv2.INTER_AREA)
    value, box = clock._find_clock(small, engine_, state["hint"])
    if value is not None:
        state["hint"] = box
    use = box if value is not None else state["hint"]
    bar = scorebar.read_bar(frame, tuple(v * scale for v in use), engine_) if use is not None else None
    return {"clock": value, "bar": bar}


def smooth_clock(st: dict, cand: Optional[int], now: float) -> Optional[int]:
    """A reading is believed if it fits the countdown so far (within 5 s) or if two readings in a row agree with each
    other (that's how the field's 8-second pause and restart get through). Between readings the clock counts down."""
    ck, pend = st.get("ck"), st.get("pend")
    if cand is not None:
        expected = ck[0] - (now - ck[1]) if ck else None
        if expected is None or abs(cand - expected) <= 5:
            st["ck"], st["pend"] = (cand, now), None
        elif pend and abs(cand - (pend[0] - (now - pend[1]))) <= 3:
            st["ck"], st["pend"] = (cand, now), None
        else:
            st["pend"] = (cand, now)
    ck = st.get("ck")
    return max(0, round(ck[0] - (now - ck[1]))) if ck else None


def _publish(match_id: int, state: dict, t: float) -> dict:
    reds = scorebar.clean_timeline([(b["t"], b.get("red")) for b in state["bar"]])
    blues = scorebar.clean_timeline([(b["t"], b.get("blue")) for b in state["bar"]])
    last_clock = state.get("shown_clock")
    snap = {"streaming": True, "video_t": round(t, 1), "clock": last_clock,
            "red": reds[-1][1] if reds else None, "blue": blues[-1][1] if blues else None,
            "red_events": scorebar.score_events(reds), "blue_events": scorebar.score_events(blues),
            "frames": state["frames"], "progress": None, "stage": "live: reading frames as they arrive"}
    d = autopilot.LIVE.setdefault(match_id, {"log": []})
    d.update(snap, updated=time.time())
    return snap


@router.post("/{match_id}/frame")
async def post_frame(match_id: int, request: Request, t: Optional[float] = None):
    """Body: one JPEG. `t` = seconds since the stream started (defaults to wall-clock time since the first frame)."""
    import cv2
    import numpy as np

    with Session(engine) as s:
        if not s.get(Match, match_id):
            raise HTTPException(404, "Match not found")
    data = await request.body()
    if not data or len(data) > MAX_FRAME_BYTES:
        raise HTTPException(413 if data else 400, "Send one JPEG frame as the request body (under 6 MB).")
    with _lock:
        st = _sessions.setdefault(match_id, _new())
    if not st["busy"].acquire(blocking=False):  # still reading the last frame: drop this one rather than fall behind
        st["skipped"] += 1
        return {"dropped": True, "skipped": st["skipped"]}

    def work():
        try:
            frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                raise HTTPException(400, "That isn't a readable JPEG.")
            now = t if t is not None else time.time() - st["started"]
            got = analyze_frame(frame, st)
            st["frames"] += 1
            st["shown_clock"] = smooth_clock(st, got["clock"], now)
            if got["clock"] is not None:
                st["clock"].append((now, got["clock"]))
            if got["bar"]:
                st["bar"].append({"t": now, **got["bar"]})
            return _publish(match_id, st, now)
        finally:
            st["busy"].release()

    return await run_in_threadpool(work)  # OCR takes ~1 s: keep the server responsive meanwhile


@router.get("/{match_id}")
def live_state(match_id: int):
    live = autopilot.LIVE.get(match_id)
    return {"streaming": bool(live and live.get("streaming")), "live": live}


@router.post("/{match_id}/finish")
def finish(match_id: int):
    """End of the match: stop the live view and return the final summary (the full analysis runs when the video is uploaded)."""
    st = _sessions.pop(match_id, None)
    if st is None:
        raise HTTPException(404, "No live stream for this match.")
    fit = clock.fit_clock(st["clock"], 30, 120, 38) if st["clock"] else None
    start = fit["start"] if fit and fit["confidence"] >= 0.25 else None
    summary = scorebar.summarize(st["bar"], start)
    live = autopilot.LIVE.get(match_id)
    if live:
        live.update(streaming=False, stage="live stream finished", updated=time.time())
    return {"frames": st["frames"], "skipped": st["skipped"], "start": start, "summary": summary}
