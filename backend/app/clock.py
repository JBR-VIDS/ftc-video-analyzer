"""Read the field's big match clock from the video and work out when the match started.

Phone footage from the stands almost always has the field timer in frame (it's how everyone knows
what's going on), and it's far more precise than sound: the clock says exactly how far into the
match each frame is. We OCR it (RapidOCR: small ONNX models bundled in a pip package, no separate
program to install) about twice a second, then fit the readings to the season's timeline.

Display format observed on real BIOBUZZ recordings: 2:30 sits still before the match, then counts
down; autonomous runs 2:30 -> 2:00; a short 0:08 -> 0:00 transition countdown follows; TeleOp then
counts 2:00 -> 0:00. Values above 2:00 can only be autonomous, which is what makes the fit
unambiguous. Tuned on two clips; the +DISPLAY_BIAS constant is calibrated against the audio buzzers.
"""
import re
from statistics import median
from typing import Optional

SAMPLE_HZ = 1.0
WORK_W = 960
MIN_CONF = 0.6
DISPLAY_BIAS = 0.5  # a clock showing 2:29 means between 0 and 1 s have elapsed; use the middle
_ocr = None
_CLOCK = re.compile(r"^\s*(\d):(\d\d)\s*$")
_FIXES = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "S": "5", "B": "8"})


def _engine():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr = RapidOCR()
    return _ocr


def ocr_available() -> bool:
    try:
        _engine()
        return True
    except Exception:
        return False


def parse_clock(text: str) -> Optional[int]:
    m = _CLOCK.match(text.translate(_FIXES).replace(";", ":").replace(".", ":"))
    if not m:
        return None
    mins, secs = int(m.group(1)), int(m.group(2))
    return mins * 60 + secs if secs < 60 else None


def _find_clock(frame, engine, hint=None):
    """The biggest `M:SS` text in the frame (the field timer, not the small time-of-day or a score).
    `hint` = last known box (x0, y0, x1, y1) in work-resolution pixels: look there first, it's faster."""
    import cv2

    h, w = frame.shape[:2]
    regions = []
    if hint:
        x0, y0, x1, y1 = hint
        pw, ph = (x1 - x0) * 0.8, (y1 - y0) * 0.8
        regions.append((max(0, int(x0 - pw)), max(0, int(y0 - ph)), min(w, int(x1 + pw)), min(h, int(y1 + ph))))
    regions.append((0, 0, w, h))
    for rx0, ry0, rx1, ry1 in regions:
        crop = frame[ry0:ry1, rx0:rx1]
        if crop.size == 0:
            continue
        found, _ = engine(cv2.copyMakeBorder(crop, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=(255, 255, 255)))
        best = None
        for box, text, conf in (found or []):
            value = parse_clock(text)
            if value is None or float(conf) < MIN_CONF:
                continue
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            bw, bh = max(xs) - min(xs), max(ys) - min(ys)
            if bh < 0.025 * h:  # too small to be the big field clock
                continue
            if best is None or bw * bh > best[0]:
                best = (bw * bh, value, (min(xs) - 20 + rx0, min(ys) - 20 + ry0, max(xs) - 20 + rx0, max(ys) - 20 + ry0))
        if best:
            return best[1], best[2]
    return None, None


def read_clock(video_path: str) -> list[tuple[float, int]]:
    """[(video_seconds, clock_seconds_remaining)] for every sample where the clock was readable."""
    import cv2

    engine = _engine()
    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    every = max(1, int(round(fps / SAMPLE_HZ)))
    samples, hint, i = [], None, 0
    while cap.grab():
        if i % every == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            small = cv2.resize(frame, (WORK_W, int(h * WORK_W / w)), interpolation=cv2.INTER_AREA)
            value, box = _find_clock(small, engine, hint)
            hint = box
            if value is not None:
                samples.append((round(i / fps, 2), value))
        i += 1
    cap.release()
    return samples


def read_screen(video_path: str, with_bar: bool = True, on_sample=None) -> dict:
    """One pass over the video that reads the clock AND the score bar under it.
    Returns {"clock": [(t, seconds)], "bar": [{t, red, blue, red_teams, blue_teams}]}."""
    import cv2

    from . import scorebar

    engine = _engine()
    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    every = max(1, int(round(fps / SAMPLE_HZ)))
    clock_samples, bar_samples, hint, i, scale = [], [], None, 0, 1.0
    while cap.grab():
        if i % every == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            scale = w / WORK_W
            small = cv2.resize(frame, (WORK_W, int(h * WORK_W / w)), interpolation=cv2.INTER_AREA)
            value, box = _find_clock(small, engine, hint)
            t = round(i / fps, 2)
            if value is not None:
                hint = box
                clock_samples.append((t, value))
            # The scoreboard is often readable when the clock isn't (cut off at the top of the frame, motion blur),
            # and the phone rarely moves far in a second: fall back to where the clock last was.
            bar_box = box if value is not None else hint
            if with_bar and bar_box is not None:
                reading = scorebar.read_bar(frame, tuple(v * scale for v in bar_box), engine)
                if reading:
                    bar_samples.append({"t": t, **reading})
            if on_sample:
                on_sample({"t": round(i / fps, 1), "progress": (i / total) if total else None,
                           "clock": value, "bar": bar_samples[-1] if bar_samples else None})
        i += 1
    cap.release()
    last_box = tuple(v * scale for v in hint) if hint else None  # full-resolution clock box, for cropping the scoreboard
    return {"clock": clock_samples, "bar": bar_samples, "box": last_box}


def fit_clock(samples: list[tuple[float, int]], auto_s: float = 30, teleop_s: float = 120,
              teleop_start: float = 38) -> Optional[dict]:
    """Match start (in video seconds) from clock readings. Pure function: easy to test.
    Autonomous readings (above the TeleOp starting value) pin the start directly; TeleOp readings pin the
    TeleOp start, and the season's timeline gives the match start from that if autonomous wasn't filmed."""
    total = auto_s + teleop_s
    auto = [(t, v) for t, v in samples if teleop_s < v < total]  # 150 itself is the static pre-match display
    teleop = [(t, v) for t, v in samples if 0 < v <= teleop_s]
    out: dict = {"readings": len(samples)}
    starts = [t - (total - v) - DISPLAY_BIAS for t, v in auto]
    if len(starts) >= 3:
        a0 = median(starts)
        good = [s for s in starts if abs(s - a0) <= 1.5]
        out.update(start=round(median(good), 2), basis="autonomous clock", agree=round(len(good) / len(starts), 2),
                   used=len(good))
    # TeleOp start from the long steady countdown (the short transition countdown is a small minority)
    t0s = [t - (teleop_s - v) - DISPLAY_BIAS for t, v in teleop]
    if len(t0s) >= 5:
        guess = median(t0s)
        good = [s for s in t0s if abs(s - guess) <= 1.5]
        if len(good) >= 5:
            tele = round(median(good), 2)
            out["teleop_start_video"] = tele
            if "start" not in out:
                out.update(start=round(tele - teleop_start, 2), basis="TeleOp clock", agree=round(len(good) / len(t0s), 2),
                           used=len(good))
            else:
                out["transition_s"] = round(tele - out["start"] - auto_s, 2)
    if "start" not in out:
        return None
    out["end_video"] = None if "teleop_start_video" not in out else round(out["teleop_start_video"] + teleop_s, 2)
    out["confidence"] = round(min(1.0, out["used"] / 8) * out["agree"], 2)
    return out
