"""Field activity from phone video, with no training.

The first version assumed a tripod: build an "empty field" background and measure what differs.
Two real recordings showed that fails: phones are handheld (and auto-exposure drifts), so 30-60% of
every frame "differed" from camera movement alone. Now:
  1. Between consecutive samples (5 per second), estimate the camera's own movement from tracked
     background features (optical flow + RANSAC similarity transform).
  2. Undo it (warp the earlier frame onto the later one) and measure what still changed. That's
     things really moving: robots, balls, people.
  3. Also report how much the camera moved, so shaky footage is flagged instead of trusted.

What this does NOT do: tell robots from referees and spectators in view, tell robots apart, or say
which one is yours. "Quiet" means nothing is moving in view, not that one robot is idle.
"""
from typing import Optional

GRID_W, GRID_H = 16, 9
SAMPLE_FPS = 5.0
WORK_W = 320
DIFF_THRESHOLD = 40        # colour levels a pixel must change (after undoing camera motion)
SHAKE_FRACTION = 0.006     # camera shift per step, as a fraction of frame width, that counts as "moving"


MIN_FIELD_FRACTION = 0.10  # smaller than this and we don't trust the mask


def field_mask(small):
    """1 where the playing mat (and what's on it) is, same size as `small` (BGR). None if no mat was found."""
    import cv2
    import numpy as np

    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    mat = ((hsv[..., 1] < 38) & (hsv[..., 2] > 150)).astype(np.uint8)
    mat = cv2.morphologyEx(mat, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    mat = cv2.morphologyEx(mat, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)))  # robots, balls
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mat)
    if n < 2:
        return None
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    mask = cv2.dilate((labels == biggest).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
    return mask if mask.mean() >= MIN_FIELD_FRACTION else None


def analyze_motion(video_path: str, start_offset: Optional[float], match_length: float,
                   fps_hint: Optional[float] = None) -> dict:
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or fps_hint or 30.0
    every = max(1, int(round(fps / SAMPLE_FPS)))
    kernel = np.ones((3, 3), np.uint8)
    heat = np.zeros((GRID_H, GRID_W), np.float64)
    activity, shake, reliable, field_share = [], [], [], []
    prev = prev_gray = None
    i = 0
    while cap.grab():
        if i % every == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            small = cv2.GaussianBlur(cv2.resize(frame, (WORK_W, max(1, int(h * WORK_W / w))),
                                                interpolation=cv2.INTER_AREA), (5, 5), 0)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            if prev is None:
                activity.append(0.0), shake.append(0.0), reliable.append(False)
            else:
                M, shift, good = _camera_motion(prev_gray, gray)
                warped = cv2.warpAffine(prev, M, (small.shape[1], small.shape[0]), flags=cv2.INTER_LINEAR,
                                        borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
                valid = cv2.warpAffine(np.full(gray.shape, 255, np.uint8), M, (small.shape[1], small.shape[0]))
                valid = cv2.erode(valid, kernel, iterations=3) > 0
                fm = field_mask(small)
                field_share.append(float(fm.mean()) if fm is not None else 0.0)
                if fm is not None:
                    valid = valid & (fm > 0)
                mask = ((cv2.absdiff(small, warped).max(axis=2) > DIFF_THRESHOLD) & valid).astype(np.uint8)
                mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
                activity.append(float(mask.sum() / max(1, valid.sum())))
                shake.append(shift / small.shape[1])
                reliable.append(good)
                heat += cv2.resize(mask.astype(np.float32), (GRID_W, GRID_H), interpolation=cv2.INTER_AREA)
            prev, prev_gray = small, gray
        i += 1
    cap.release()
    if len(activity) < 10:
        raise ValueError("Video is too short to analyze.")

    act = np.array(activity)
    step = every / fps
    sh = np.array(shake)
    noise = float(np.percentile(act, 10))
    busy_ref = float(np.percentile(act, 90))
    quiet_level = noise + 0.2 * max(busy_ref - noise, 1e-6)
    moved = float((sh > SHAKE_FRACTION).mean())

    result = {
        "step_s": round(step, 3), "duration_s": round(len(act) * step, 1), "samples": len(act),
        "quiet_level": round(quiet_level, 5), "busy_level": round(busy_ref, 5),
        "heatmap": [[round(float(v), 4) for v in row] for row in (heat / max(heat.max(), 1e-9))],
        "heatmap_size": [GRID_W, GRID_H],
        "activity": [round(float(a), 5) for a in act],
        "camera": {"moving_pct": round(moved, 3), "typical_shift_pct": round(float(np.median(sh)) * 100, 2),
                   "tracked_pct": round(float(np.mean(reliable[1:])), 3),
                   "steady": bool(moved < 0.15)},
        "field": {"found_pct": round(float(np.mean([x > 0 for x in field_share])) if field_share else 0.0, 2),
                  "typical_area_pct": round(float(np.median([x for x in field_share if x > 0])) * 100, 1)
                  if any(x > 0 for x in field_share) else None},
    }
    if start_offset is not None:
        apply_start(result, start_offset, match_length)
    return result


def _camera_motion(prev_gray, gray):
    """Similarity transform taking the previous frame onto this one (2x3), the shift in pixels it
    represents, and whether it was trustworthy. Falls back to 'camera didn't move'."""
    import cv2
    import numpy as np

    identity = np.array([[1, 0, 0], [0, 1, 0]], np.float64)
    pts = cv2.goodFeaturesToTrack(prev_gray, maxCorners=300, qualityLevel=0.01, minDistance=7)
    if pts is None or len(pts) < 20:
        return identity, 0.0, False
    nxt, status, _ = cv2.calcOpticalFlowPyrLK(prev_gray, gray, pts, None, winSize=(21, 21), maxLevel=3)
    keep = status.reshape(-1) == 1
    if keep.sum() < 20:
        return identity, 0.0, False
    M, inliers = cv2.estimateAffinePartial2D(pts[keep], nxt[keep], method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if M is None or inliers is None or inliers.sum() < 15:
        return identity, 0.0, False
    h, w = gray.shape
    corners = np.array([[0, 0], [w, 0], [0, h], [w, h]], np.float64)
    moved = corners @ M[:, :2].T + M[:, 2] - corners  # how far the frame corners shift
    return M, float(np.abs(moved).max()), True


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
