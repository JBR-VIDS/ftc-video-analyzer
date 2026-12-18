"""Read the live alliance scores (and team numbers) off the field's scoreboard screen, from phone video.

The screen under the match clock shows, left to right: red teams, RED SCORE on an orange box, BLUE SCORE
on a cyan box, blue teams. We find the bar from where the clock is, OCR it, tell red from blue by the colour
behind each number, and turn the readings into a score timeline: when each alliance's score rose and by how much.

This is alliance-level: it can't say which robot scored. It is the closest thing to "scores from phone
video" that needs no trained model, and the official FTCScout result checks it.
"""
import re
from typing import Optional

BAR_BELOW = (0.05, 2.4)   # bar = this many clock-box heights below the clock box...
BAR_SIDE = 2.2            # ...and this many clock-box widths to each side
MIN_CONF = 0.5
MAX_JUMP = 60  # no single scoring event adds this much; a bigger jump is a misread (e.g. 93 -> 193)


def _side_of(frame, box) -> Optional[str]:
    """'red' if the number sits on an orange/red patch, 'blue' if on cyan/blue, else None."""
    import numpy as np

    h, w = frame.shape[:2]
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    ex0, ey0 = max(0, int(x0 - 0.5 * bw)), max(0, int(y0 - 0.3 * bh))
    ex1, ey1 = min(w, int(x1 + 0.5 * bw)), min(h, int(y1 + 0.3 * bh))
    patch = frame[ey0:ey1, ex0:ex1].reshape(-1, 3).astype(int)
    patch = patch[patch.min(axis=1) < 190]  # drop the white digits themselves
    if len(patch) < 20:
        return None
    b, g, r = np.median(patch, axis=0)
    if r - b > 60:
        return "red"
    if b - r > 40:
        return "blue"
    return None


def read_bar(frame, clock_box, engine) -> Optional[dict]:
    """frame: full-resolution BGR. clock_box: (x0, y0, x1, y1) of the clock digits in the same pixels.
    Returns {red, blue, red_teams, blue_teams} (any may be missing) or None if no bar was found."""
    import cv2

    h, w = frame.shape[:2]
    x0, y0, x1, y1 = clock_box
    cw, ch = x1 - x0, y1 - y0
    top, bottom = int(y1 + BAR_BELOW[0] * ch), int(y1 + BAR_BELOW[1] * ch)
    left, right = int(x0 - BAR_SIDE * cw), int(x1 + BAR_SIDE * cw)
    left, top, right, bottom = max(0, left), max(0, top), min(w, right), min(h, bottom)
    if bottom - top < 20 or right - left < 60:
        return None
    out = {"red": None, "blue": None, "red_teams": [], "blue_teams": []}
    seen = False
    cx = (right - left) / 2
    # Pass 1: the score digits are small (about a third of the clock's height) so they need a tight crop and a
    # big upscale. Pass 2: the wider strip for team numbers.
    # Sized from the clock's WIDTH: its height is unreliable when the phone cuts the clock off at the top.
    mid = x0 + 0.5 * cw
    sx0, sx1 = int(mid - 0.4 * cw), int(mid + 0.4 * cw)
    sy0, sy1 = int(y1 + 0.08 * cw), int(y1 + 0.6 * cw)
    sx0, sy0, sx1, sy1 = max(0, sx0), max(0, sy0), min(w, sx1), min(h, sy1)
    if sx1 - sx0 > 30 and sy1 - sy0 > 10:
        up = cv2.resize(frame[sy0:sy1, sx0:sx1], None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
        found, _ = engine(up)
        for pts, text, conf in (found or []):
            text = text.strip()
            if float(conf) < MIN_CONF or not re.fullmatch(r"\d{1,3}", text) or int(text) > 400:
                continue
            xs, ys = [q[0] / 4 for q in pts], [q[1] / 4 for q in pts]
            box = (min(xs) + sx0, min(ys) + sy0, max(xs) + sx0, max(ys) + sy0)
            side = _side_of(frame, box)
            if side and out[side] is None:
                out[side] = int(text)
                seen = True
    crop = frame[top:bottom, left:right]
    up = cv2.resize(crop, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    found, _ = engine(up)
    for pts, text, conf in (found or []):
        text = text.strip()
        if float(conf) < MIN_CONF or not re.fullmatch(r"\d{5}", text):
            continue
        xs = [q[0] / 2 for q in pts]
        (out["red_teams"] if (min(xs) + max(xs)) / 2 < cx else out["blue_teams"]).append(int(text))
        seen = True
    return out if seen else None


def clean_timeline(samples: list[tuple[float, Optional[int]]], confirm: int = 2) -> list[tuple[float, int]]:
    """Turn noisy readings into a staircase. Scores only go up during a match, so a reading is believed
    when `confirm` readings in a row agree on a higher value (a single misread can't move it)."""
    out, current, run_v, run_n = [], None, None, 0
    for t, v in samples:
        if v is None:
            continue
        if current is None:
            if run_v == v:
                run_n += 1
            else:
                run_v, run_n = v, 1
            if run_n >= confirm:
                current = v
                out.append((t, v))
            continue
        if current < v <= current + MAX_JUMP:
            if run_v == v:
                run_n += 1
            else:
                run_v, run_n = v, 1
            if run_n >= confirm:
                current = v
                out.append((t, v))
        else:
            run_v, run_n = None, 0
    return out


def score_events(timeline: list[tuple[float, int]]) -> list[dict]:
    return [{"t": t, "points": v - p} for (_, p), (t, v) in zip(timeline, timeline[1:])]


def summarize(bar_samples: list[dict], start: Optional[float], auto_end: float = 30.0) -> dict:
    """bar_samples: [{t, red, blue, red_teams, blue_teams}] -> timelines in match time, events, team numbers."""
    from collections import Counter

    out: dict = {"readings": len(bar_samples)}
    for side in ("red", "blue"):
        tl = clean_timeline([(s["t"], s.get(side)) for s in bar_samples])
        shift = start or 0.0
        out[side] = {
            "timeline": [{"t": round(t - shift, 1), "score": v} for t, v in tl],
            "events": [{"t": round(e["t"] - shift, 1), "points": e["points"]} for e in score_events(tl)],
            "last": tl[-1][1] if tl else None,
            "last_t": round(tl[-1][0] - shift, 1) if tl else None,
        }
        if start is not None:
            before = [v for t, v in tl if t - shift <= auto_end]
            # only claim a value if the scoreboard was actually seen by then; otherwise it's unknown, not zero
            out[side]["at_auto_end"] = before[-1] if before else None
        votes = Counter(n for s in bar_samples for n in s.get(f"{side}_teams", []))
        out[f"{side}_teams"] = [n for n, c in votes.most_common(2) if c >= 3]
    return out
