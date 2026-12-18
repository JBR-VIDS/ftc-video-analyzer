"""Video -> model input, and model output -> events.

Shared by training (ml/) and by the app's auto-detect button, so the model always sees
footage prepared exactly the way it was trained. Needs only numpy and OpenCV.

How the score detector works:
  1. A person marks the goal once per video (a box, saved as fractions of the frame).
  2. We sample the video at SAMPLE_FPS, crop the goal box, and shrink it to SIZE x SIZE.
  3. Overlapping windows of WINDOW frames (about 0.8 s) go through the model, which outputs
     "probability a score happened in the middle of this window".
  4. Peaks in that probability curve above a threshold become score events.
"""
from dataclasses import dataclass

import numpy as np

SAMPLE_FPS = 10  # frames per second we look at
SIZE = 64  # goal crop is resized to SIZE x SIZE pixels
WINDOW = 8  # frames per model input (0.8 s at 10 fps)
STRIDE = 2  # frames between window starts (0.2 s)


@dataclass
class Roi:
    """Goal box as fractions of the frame (0..1), so it survives any video resolution."""
    x: float
    y: float
    w: float
    h: float

    def to_pixels(self, width: int, height: int, pad: float = 0.15) -> tuple[int, int, int, int]:
        # A little padding so balls just above or beside the goal are still in view.
        px, py = self.w * pad, self.h * pad
        x0 = max(0, int((self.x - px) * width))
        y0 = max(0, int((self.y - py) * height))
        x1 = min(width, int((self.x + self.w + px) * width))
        y1 = min(height, int((self.y + self.h + py) * height))
        if x1 - x0 < 4 or y1 - y0 < 4:
            raise ValueError("Goal box is too small")
        return x0, y0, x1, y1


def read_roi_frames(video_path: str, roi: Roi, sample_fps: int = SAMPLE_FPS, size: int = SIZE):
    """Returns (frames uint8 [T, size, size, 3] RGB, times float [T] in video seconds)."""
    import cv2

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"Can't open video {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    x0, y0, x1, y1 = roi.to_pixels(width, height)

    frames, times = [], []
    step = fps / sample_fps
    next_pick, index = 0.0, 0
    while True:
        ok = cap.grab()  # grab() skips decoding the frames we don't use... mostly
        if not ok:
            break
        if index >= next_pick:
            ok, frame = cap.retrieve()
            if not ok:
                break
            crop = cv2.resize(frame[y0:y1, x0:x1], (size, size), interpolation=cv2.INTER_AREA)
            frames.append(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
            times.append(index / fps)
            next_pick += step
        index += 1
    cap.release()
    if not frames:
        raise ValueError("Video has no readable frames")
    return np.stack(frames), np.asarray(times, dtype=np.float32)


def make_windows(frames: np.ndarray, times: np.ndarray, window: int = WINDOW, stride: int = STRIDE):
    """Overlapping clips for the model.

    Returns (clips float32 [N, 3, window, size, size] scaled 0..1, centers float [N] video seconds).
    """
    if len(frames) < window:
        return np.zeros((0, 3, window, frames.shape[1], frames.shape[2]), np.float32), np.zeros(0, np.float32)
    starts = range(0, len(frames) - window + 1, stride)
    clips = np.stack([frames[s:s + window] for s in starts])  # N, T, H, W, C
    clips = clips.transpose(0, 4, 1, 2, 3).astype(np.float32) / 255.0  # N, C, T, H, W
    centers = np.asarray([(times[s] + times[s + window - 1]) / 2 for s in starts], dtype=np.float32)
    return clips, centers


def label_windows(centers: np.ndarray, score_times: list[float], tolerance: float = 0.3,
                  reaction: float = 0.25) -> np.ndarray:
    """1 where a tagged score falls near the window's middle, else 0.

    People press the key a moment AFTER the ball goes in, so tags are shifted back by
    `reaction` seconds before matching.
    """
    labels = np.zeros(len(centers), np.float32)
    for t in score_times:
        labels[np.abs(centers - (t - reaction)) <= tolerance] = 1.0
    return labels


def pick_events(centers: np.ndarray, probs: np.ndarray, threshold: float, min_gap: float = 1.0):
    """Turn a probability curve into events: local peaks above threshold, at least min_gap apart."""
    order = np.argsort(-probs)
    chosen: list[int] = []
    for i in order:
        if probs[i] < threshold:
            break
        if all(abs(centers[i] - centers[j]) >= min_gap for j in chosen):
            chosen.append(int(i))
    return sorted(((float(centers[i]), float(probs[i])) for i in chosen), key=lambda e: e[0])


def match_events(predicted: list[float], truth: list[float], tolerance: float = 1.0) -> dict:
    """Event-level scoring: a prediction counts if it's within `tolerance` s of an unused true event."""
    truth_left = sorted(truth)
    hits = 0
    for p in sorted(predicted):
        best = min(truth_left, key=lambda t: abs(t - p), default=None)
        if best is not None and abs(best - p) <= tolerance:
            hits += 1
            truth_left.remove(best)
    fp = len(predicted) - hits
    fn = len(truth) - hits
    precision = hits / len(predicted) if predicted else (1.0 if not truth else 0.0)
    recall = hits / len(truth) if truth else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"true_positives": hits, "false_positives": fp, "missed": fn,
            "precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3)}
