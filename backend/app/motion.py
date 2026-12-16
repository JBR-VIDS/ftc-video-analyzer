"""Field activity from a fixed camera, with no training.

With the camera on a tripod, the background is the same every frame, so anything that differs
from the "empty field" is robots, balls or people. We build the empty field as the median of
frames spread across the video (robots move, so they drop out of the median), then measure
how much differs, where, and when.

What this does NOT do: tell robots apart, or say which one is yours. "Quiet" means the whole
field is still, not that one robot is idle.
"""
from typing import Optional

GRID_W, GRID_H = 16, 9
SAMPLE_FPS = 5.0
WORK_W = 192
DIFF_THRESHOLD = 40  # colour levels (0-255) a pixel must change to count as "different"


def analyze_motion(video_path: str, start_offset: Optional[float], match_length: float,
                   fps_hint: Optional[float] = None) -> dict:
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or fps_hint or 30.0
    every = max(1, int(round(fps / SAMPLE_FPS)))
    frames, times = [], []
    i = 0
    while cap.grab():
        if i % every == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            small = cv2.resize(frame, (WORK_W, max(1, int(h * WORK_W / w))), interpolation=cv2.INTER_AREA)
            g = cv2.GaussianBlur(small, (5, 5), 0)  # colour: a red robot on a gray floor is invisible in gray
            frames.append(g)
            times.append(i / fps)
        i += 1
    cap.release()
    if len(frames) < 10:
        raise ValueError("Video is too short to analyze.")

    stack = np.stack(frames)
    pick = np.linspace(0, len(stack) - 1, min(41, len(stack))).astype(int)
    background = np.median(stack[pick], axis=0).astype(np.uint8)

    kernel = np.ones((3, 3), np.uint8)
    heat = np.zeros((GRID_H, GRID_W), np.float64)
    activity = []
    for g in stack:
        mask = (cv2.absdiff(g, background).max(axis=2) > DIFF_THRESHOLD).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        activity.append(float(mask.mean()))
        heat += cv2.resize(mask.astype(np.float32), (GRID_W, GRID_H), interpolation=cv2.INTER_AREA)
    act = np.array(activity)
    step = every / fps
    duration = len(frames) * step

    # "Busy" is judged against this match's own typical level, so it works at any distance/lighting.
    noise = float(np.percentile(act, 10))
    busy_ref = float(np.percentile(act, 90))
    quiet_level = noise + 0.2 * max(busy_ref - noise, 1e-6)

    result = {
        "step_s": round(step, 3), "duration_s": round(duration, 1), "samples": len(frames),
        "quiet_level": round(quiet_level, 5), "busy_level": round(busy_ref, 5),
        "heatmap": [[round(float(v), 4) for v in row] for row in (heat / max(heat.max(), 1e-9))],
        "heatmap_size": [GRID_W, GRID_H],
        "activity": [round(float(a), 5) for a in act],
    }
    if start_offset is not None:
        apply_start(result, start_offset, match_length)
    return result


def apply_start(result: dict, start: float, match_length: float) -> dict:
    """Add the numbers that need match time (quiet stretches) once the start is known."""
    result.update(_match_windows(result["activity"], result["step_s"], start, match_length, result["quiet_level"]))
    return result


def _match_windows(act, step: float, start: float, length: float, quiet_level: float) -> dict:
    import numpy as np

    act = np.asarray(act)

    t = np.arange(len(act)) * step - start
    inside = (t >= 0) & (t < length)
    if not inside.any():
        return {"match_activity_mean": None, "quiet_gaps": []}
    gaps, begin = [], None
    for ti, a, ok in zip(t, act, inside):
        quiet = ok and a <= quiet_level
        if quiet and begin is None:
            begin = ti
        if (not quiet) and begin is not None:
            gaps.append((begin, ti))
            begin = None
    if begin is not None:
        gaps.append((begin, float(t[inside][-1]) + step))
    gaps = [{"start": round(a, 1), "end": round(b, 1), "duration": round(b - a, 1)}
            for a, b in gaps if b - a >= 5.0]
    return {
        "match_activity_mean": round(float(act[inside].mean()), 5),
        "quiet_gaps": gaps,
        "quiet_total_s": round(sum(g["duration"] for g in gaps), 1),
    }
