"""Builds small fake match recordings (a fixed camera, robots as moving boxes, field sounds)."""
import subprocess
import wave
from pathlib import Path

import numpy as np

from app import media

RATE = 16000


def make_audio(path: Path, length_s: float, beeps: list[float], seed=0, claps: list[float] = ()):
    rng = np.random.default_rng(seed)
    t = np.arange(int(length_s * RATE)) / RATE
    x = rng.normal(0, 0.02, len(t))  # crowd murmur
    x += 0.03 * np.sin(2 * np.pi * 120 * t) * (1 + np.sin(t))  # rumble
    for b in beeps:  # like the real field buzzer: a 1.6 s ladder of steady lines around 3.3 kHz
        m = (t >= b) & (t < b + 1.6)
        for f in range(3100, 3700, 90):
            x[m] += 0.02 * np.sin(2 * np.pi * f * t[m])
    # crowd-like speech: gliding harmonics that must NOT look like a buzzer
    for c0 in np.arange(2, length_s - 3, 4.0):
        m = (t >= c0) & (t < c0 + 1.5)
        glide = 200 + 120 * (t[m] - c0)
        for h in range(1, 20):
            x[m] += 0.015 * np.sin(2 * np.pi * h * np.cumsum(glide) / RATE)
    for c in claps:  # short, broadband clap: must be ignored
        i = int(c * RATE)
        x[i:i + 300] += rng.normal(0, 0.5, 300)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def make_video(path: Path, length_s: float, active: tuple[float, float], fps=15, size=(320, 180), beeps=None,
               claps=(), seed=0):
    """Gray field with a few static markings; two 'robots' move only during `active`."""
    import cv2

    silent = path.with_suffix(".silent.mp4")
    wr = cv2.VideoWriter(str(silent), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    w, h = size
    for i in range(int(length_s * fps)):
        t = i / fps
        f = np.full((h, w, 3), 90, np.uint8)
        cv2.rectangle(f, (10, 10), (w - 10, h - 10), (200, 200, 200), 2)
        cv2.circle(f, (w // 2, h // 2), 20, (60, 60, 160), -1)
        if active[0] <= t < active[1]:
            u = t - active[0]
            x1 = int(40 + (w - 120) * (0.5 + 0.5 * np.sin(u * 0.9)))
            y1 = int(40 + (h - 100) * (0.5 + 0.5 * np.cos(u * 0.7)))
            cv2.rectangle(f, (x1, y1), (x1 + 28, y1 + 28), (30, 30, 230), -1)
            x2 = int(w - 70 - (w - 150) * (0.5 + 0.5 * np.sin(u * 0.5 + 1)))
            cv2.rectangle(f, (x2, 120), (x2 + 28, 148), (230, 60, 30), -1)
        wr.write(f)
    wr.release()
    if beeps is None:
        return silent
    wav = path.with_suffix(".wav")
    make_audio(wav, length_s, beeps, seed, claps)
    subprocess.run([media.ffmpeg_path(), "-v", "error", "-y", "-i", str(silent), "-i", str(wav), "-c:v", "copy",
                    "-c:a", "aac", "-shortest", str(path)], check=True)
    return path
