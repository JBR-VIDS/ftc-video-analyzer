"""Find when the match starts inside a recording, with no human help.

The field plays sounds at known moments (start buzzer, end of autonomous, TeleOp start, endgame,
end of match). The season config lists them as match-seconds. We find loud onsets in the audio,
then look for the start time at which the most of those sounds line up. Matching the whole
pattern (not just "the loudest beep") is what makes this robust to crowd noise and cheering.

If the audio can't settle it, the caller falls back to when the field starts moving.
NOT yet tuned on real recordings: the threshold constants below are the first thing to adjust.
"""
from dataclasses import dataclass

import numpy as np

HOP_S = 0.02
WIN_S = 0.05
ONSET_DB = 9.0        # a sound must be this much louder than the surrounding noise
BACKGROUND_S = 6.0    # "surrounding noise" = median level over this long a stretch
MERGE_S = 1.0         # onsets closer than this are one sound
TOLERANCE_S = 1.5     # how far a sound may be from where the schedule says it should be


@dataclass
class Onset:
    t: float
    strength: float  # dB above the noise around it


def find_onsets(audio: np.ndarray, rate: int) -> list[Onset]:
    hop, win = int(rate * HOP_S), int(rate * WIN_S)
    n = (len(audio) - win) // hop
    if n < 10:
        return []
    idx = np.arange(win)[None, :] + hop * np.arange(n)[:, None]
    frames = audio[idx] * np.hanning(win)[None, :]
    spec = np.abs(np.fft.rfft(frames, axis=1))
    freqs = np.fft.rfftfreq(win, 1 / rate)
    band = (freqs >= 300) & (freqs <= 5000)  # field buzzers/beeps live here; skips rumble and hiss
    level = 20 * np.log10(np.sqrt((spec[:, band] ** 2).mean(axis=1)) + 1e-9)

    # Noise floor: a running median, computed on a coarse grid so long videos stay fast.
    half = int(BACKGROUND_S / HOP_S / 2)
    step = max(1, half // 10)
    centers = np.arange(0, n, step)
    floor_pts = np.array([np.median(level[max(0, c - half):c + half + 1]) for c in centers])
    floor = np.interp(np.arange(n), centers, floor_pts)
    excess = level - floor

    # Sounds are sustained (a buzzer lasts ~0.5 s+), clicks and claps are not: smooth over 0.3 s.
    k = max(1, int(0.3 / HOP_S))
    smooth = np.convolve(excess, np.ones(k) / k, mode="same")
    hot = smooth > ONSET_DB
    onsets, i = [], 0
    while i < n:
        if hot[i]:
            j = i
            while j < n and hot[j]:
                j += 1
            peak = float(smooth[i:j].max())
            if (j - i) * HOP_S >= 0.2:  # lasts at least 0.2 s
                onsets.append(Onset(round(i * HOP_S, 2), peak))
            i = j
        else:
            i += 1
    merged: list[Onset] = []
    for o in onsets:
        if merged and o.t - merged[-1].t < MERGE_S:
            if o.strength > merged[-1].strength:
                merged[-1] = Onset(merged[-1].t, o.strength)
            continue
        merged.append(o)
    return merged


def fit_schedule(onsets: list[Onset], cues: list[float], tolerance: float = TOLERANCE_S) -> dict | None:
    """Pick the match start whose expected sounds best line up with the onsets found.
    cues[0] must be 0 (the start sound). Returns None when no start explains enough of them."""
    if not cues or not onsets:
        return None
    needed = max(2, (len(cues) + 1) // 2)
    best = None
    for start in onsets:
        matched, total = [], 0.0
        for cue in cues:
            near = [o for o in onsets if abs(o.t - (start.t + cue)) <= tolerance]
            if near:
                o = min(near, key=lambda o: abs(o.t - (start.t + cue)))
                matched.append({"cue": cue, "at": o.t})
                total += o.strength
        if len(matched) < needed or not any(m["cue"] == cues[0] for m in matched):
            continue
        key = (len(matched), total)
        if best is None or key > best[0]:
            best = (key, start.t, matched)
    if best is None:
        return None
    (count, _), start_t, matched = best
    # Refine with the average error of the other matches, so one off-by-a-bit start doesn't stick.
    errors = [m["at"] - (start_t + m["cue"]) for m in matched]
    start_t = round(start_t + float(np.median(errors)), 2)
    return {"start": start_t, "matched": count, "of": len(cues), "cues": matched,
            "confidence": round(count / len(cues), 2)}


def timing_from_audio(audio: np.ndarray, rate: int, cues: list[float]) -> dict | None:
    return fit_schedule(find_onsets(audio, rate), cues)


def start_from_motion(activity: list[float], step_s: float, quiet_level: float) -> float | None:
    """Fallback: the first time the field gets busy and stays busy (robots start moving).
    `activity` is one number per `step_s` seconds. Weak: people on the field before the match
    also make it busy, so callers mark this low-confidence."""
    run = max(1, int(round(2.0 / step_s)))
    for i in range(len(activity) - run):
        if all(a > quiet_level for a in activity[i:i + run]):
            return round(i * step_s, 2)
    return None
