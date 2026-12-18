"""Find when the match starts inside a recording, with no human help.

Tuned on two real phone recordings of BIOBUZZ matches (1080p, from the audience, loud crowd).
What the real audio looks like: crowd and speech are loud and continuous, so "loudest moment"
finds nothing. The field buzzers, though, are a ladder of steady, narrow tones around 3-4 kHz
lasting 1-3 s. Speech and cheering don't hold a pitch that steady, so we look for several
narrow spectral lines that stay put for ~0.7 s ("persistent tonal lines").

Sounds that were found reliably in both recordings (match seconds, 0 = start of autonomous):
  30    end-of-autonomous buzzer      (matches the on-screen clock)
  38.9  TeleOp start                  (weaker; 8 s transition + ~0.9 s, same in both recordings)
  158   end-of-match buzzer           (only when the recording runs that long)
The start sound itself was NOT distinctive in either recording, so it isn't used. The season
config's `sound_cues` lists these; the best start is the one lining up the most of them.

If the audio can't settle it, the caller falls back to when the field starts moving.
"""
from dataclasses import dataclass

import numpy as np

NFFT = 4096           # 0.256 s window at 16 kHz: ~4 Hz resolution, enough to see steady lines
HOP = 1024
BAND_HZ = (1000, 6000)
LINE_PROMINENCE_DB = 9.0   # a line must stand this far above the spectrum around it (+-120 Hz)
PERSIST_S = 0.7            # ...in the same frequency bin for this long
MIN_LINES = 4              # at least this many such lines at once = a buzzer
MERGE_S = 1.0
TOLERANCE_S = 1.5          # how far a sound may be from where the schedule says it should be


@dataclass
class Onset:
    t: float
    strength: float  # most persistent lines seen at once


def find_onsets(audio: np.ndarray, rate: int) -> list[Onset]:
    n = (len(audio) - NFFT) // HOP
    if n < 10:
        return []
    freqs = np.fft.rfftfreq(NFFT, 1 / rate)
    band = (freqs >= BAND_HZ[0]) & (freqs <= BAND_HZ[1])
    k = 30  # bins either side for the local floor (~120 Hz)
    L = max(1, int(PERSIST_S * rate / HOP))
    window = np.hanning(NFFT)

    peaks = np.zeros((n, int(band.sum())), dtype=bool)
    for lo in range(0, n, 256):  # in chunks, so a 10-minute video doesn't need gigabytes
        hi = min(n, lo + 256)
        idx = np.arange(NFFT)[None, :] + HOP * np.arange(lo, hi)[:, None]
        spec = 20 * np.log10(np.abs(np.fft.rfft(audio[idx] * window, axis=1))[:, band] + 1e-9)
        padded = np.pad(spec, ((0, 0), (k, k)), mode="edge")
        floor = np.median(np.lib.stride_tricks.sliding_window_view(padded, 2 * k + 1, axis=1), axis=2)
        peaks[lo:hi] = (spec - floor) > LINE_PROMINENCE_DB

    # A bin counts only if it is a line for L frames in a row (starting at this frame).
    padded = np.pad(peaks, ((0, L - 1), (0, 0)))
    persistent = np.lib.stride_tricks.sliding_window_view(padded, L, axis=0).all(axis=2)
    lines = persistent.sum(axis=1)

    onsets: list[Onset] = []
    last = -1e9
    for i in np.where(lines >= MIN_LINES)[0]:
        t = float(round(i * HOP / rate + NFFT / 2 / rate, 2))  # centre of the frame the tone started in
        if onsets and t - last < MERGE_S:  # same buzzer, still sounding
            onsets[-1].strength = max(onsets[-1].strength, float(lines[i]))
        else:
            onsets.append(Onset(t, float(lines[i])))
        last = t
    return onsets


def fit_schedule(onsets: list[Onset], cues: list[float], tolerance: float = TOLERANCE_S) -> dict | None:
    """Pick the match start at which the most expected sounds line up with sounds actually heard.
    Needs at least 2 of them to agree (one lone buzzer could be anything). Returns None otherwise."""
    if len(cues) < 2 or not onsets:
        return None
    best = None
    for o in onsets:
        for c in cues:
            start = o.t - c
            matched, total = [], 0.0
            for cue in cues:
                near = [x for x in onsets if abs(x.t - (start + cue)) <= tolerance]
                if near:
                    x = min(near, key=lambda x: abs(x.t - (start + cue)))
                    matched.append({"cue": cue, "at": x.t})
                    total += x.strength
            if len(matched) < 2:
                continue
            key = (len(matched), total)
            if best is None or key > best[0]:
                best = (key, start, matched)
    if best is None:
        return None
    (count, _), start_t, matched = best
    errors = [m["at"] - (start_t + m["cue"]) for m in matched]
    start_t = round(float(start_t + np.median(errors)), 2)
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
