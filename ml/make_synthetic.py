"""Make fake but labelled FTC-style match videos, to prove the AI pipeline works end to end.

This exists because the real training data doesn't exist yet. The videos have a goal, robots
driving around (sometimes blocking the goal), balls scored, missed shots bouncing off the rim,
balls rolling past the goal, camera noise and lighting flicker, and hand-style tags with human
reaction delay. Everything is put into the app exactly like real matches would be.

A model trained on this proves the CODE works. It says nothing about real BIOBUZZ footage,
which looks different. Matches it creates are under the competition "SYNTHETIC TEST DATA",
and the model remembers it was trained on synthetic data.

Usage: python ml/make_synthetic.py --matches 16 --data-dir /tmp/synthetic-data
"""
import argparse
import math
import random
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from common import SYNTHETIC_COMPETITION, use_data_dir

W, H, FPS = 640, 360, 30
BALL = (40, 205, 245)  # BGR yellow-ish "pollen"


def background(rng):
    import cv2

    img = np.full((H, W, 3), (60, 64, 70), np.uint8)
    cv2.rectangle(img, (0, 0), (W, 70), (40, 36, 34), -1)  # stands
    for _ in range(140):  # audience blobs
        x, y = rng.integers(0, W), rng.integers(5, 65)
        cv2.circle(img, (int(x), int(y)), int(rng.integers(3, 7)), tuple(int(c) for c in rng.integers(40, 160, 3)), -1)
    cv2.rectangle(img, (20, 80), (W - 20, H - 10), (120, 124, 128), -1)  # field tiles
    for x in range(20, W - 20, 52):
        cv2.line(img, (x, 80), (x, H - 10), (105, 108, 112), 1)
    for y in range(80, H - 10, 45):
        cv2.line(img, (20, y), (W - 20, y), (105, 108, 112), 1)
    cv2.rectangle(img, (20, 80), (W - 20, H - 10), (30, 30, 30), 3)  # wall
    return img


def plan_events(rng, offset):
    """Score and miss times (video seconds) spread over auto and teleop."""
    events = []

    def add(kind, lo, hi, n):
        tries = 0
        while n and tries < 500:
            tries += 1
            t = offset + rng.uniform(lo, hi)
            if all(abs(t - e[1]) > 2.2 for e in events):
                events.append((kind, t))
                n -= 1

    add("score", 3, 28, int(rng.integers(1, 4)))
    add("score", 40, 155, int(rng.integers(8, 17)))
    add("miss", 3, 155, int(rng.integers(3, 7)))
    add("roll", 3, 155, int(rng.integers(4, 9)))  # ball rolling past the goal: a distractor
    return sorted(events, key=lambda e: e[1])


def render(path, rng, offset, duration, goal, events, alliance):
    import cv2

    base = background(rng)
    gx, gy, gw, gh = goal
    noise = [rng.normal(0, 6, (H, W, 3)).astype(np.int16) for _ in range(12)]
    robots = [{"x": rng.uniform(60, W - 120), "y": rng.uniform(150, H - 80), "vx": 0.0, "vy": 0.0,
               "c": (60, 60, 200) if i < 2 else (200, 110, 50)} for i in range(4)]
    flights = []
    for kind, t in events:
        d = rng.uniform(0.5, 0.9)
        sx, sy = rng.uniform(80, W - 80), rng.uniform(230, H - 40)
        flights.append({"kind": kind, "t_end": t, "t0": t - d, "sx": sx, "sy": sy,
                        "tx": gx + gw / 2 + rng.uniform(-gw * 0.2, gw * 0.2), "side": rng.choice([-1, 1]),
                        "r": int(rng.integers(5, 8))})
    rim = (60, 60, 210) if alliance == "red" else (210, 120, 40)

    proc = subprocess.Popen(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)], stdin=subprocess.PIPE)
    n_frames = int(duration * FPS)
    for f in range(n_frames):
        t = f / FPS
        img = base.copy()
        # goal back wall (behind balls)
        cv2.rectangle(img, (gx, gy), (gx + gw, gy + gh), (45, 45, 50), -1)
        for k in range(gx, gx + gw, 6):
            cv2.line(img, (k, gy), (k, gy + gh), (70, 70, 75), 1)
        # robots wander
        for r in robots:
            r["vx"] = 0.9 * r["vx"] + rng.normal(0, 0.6)
            r["vy"] = 0.9 * r["vy"] + rng.normal(0, 0.6)
            r["x"] = float(np.clip(r["x"] + r["vx"], 30, W - 90))
            r["y"] = float(np.clip(r["y"] + r["vy"], gy - 10, H - 70))
            x, y = int(r["x"]), int(r["y"])
            cv2.rectangle(img, (x, y), (x + 58, y + 46), r["c"], -1)
            cv2.rectangle(img, (x + 8, y + 8), (x + 50, y + 38), (30, 30, 30), 2)
        # balls in flight
        for fl in flights:
            if not (fl["t0"] <= t <= fl["t_end"] + 1.2):
                continue
            if fl["kind"] == "roll":  # rolls along the floor in front of the goal
                u = (t - fl["t0"]) / 1.6
                if u > 1:
                    continue
                x, y = gx - 120 + u * (gw + 240), gy + gh + 18
            elif t <= fl["t_end"]:  # arc toward the goal opening
                u = (t - fl["t0"]) / (fl["t_end"] - fl["t0"])
                x = fl["sx"] + (fl["tx"] - fl["sx"]) * u
                y = fl["sy"] + (gy - 6 - fl["sy"]) * u - 120 * math.sin(math.pi * u) * (1 - 0.5 * u)
            elif fl["kind"] == "score":  # drops into the goal, hidden behind the front lip
                u = (t - fl["t_end"]) / 0.25
                if u > 1:
                    continue
                x, y = fl["tx"], gy - 6 + u * (gh * 0.6)
            else:  # miss: bounces off the rim and falls away
                u = t - fl["t_end"]
                x = fl["tx"] + fl["side"] * 70 * u
                y = gy - 6 - 60 * u + 260 * u * u
                if y > H - 12:
                    continue
            cv2.circle(img, (int(x), int(y)), fl["r"], BALL, -1)
            cv2.circle(img, (int(x - 2), int(y - 2)), max(1, fl["r"] // 3), (170, 245, 255), -1)
        # goal front lip (in front of balls inside the goal)
        cv2.rectangle(img, (gx - 3, gy + int(gh * 0.35)), (gx + gw + 3, gy + gh), (80, 80, 88), -1)
        cv2.rectangle(img, (gx - 4, gy - 4), (gx + gw + 4, gy + 2), rim, -1)
        # camera noise and lighting flicker
        img = np.clip(img.astype(np.int16) * (1 + 0.04 * math.sin(t * 0.7)) + noise[f % len(noise)], 0, 255)
        proc.stdin.write(img.astype(np.uint8).tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--matches", type=int, default=16)
    ap.add_argument("--data-dir", required=True, help="app data folder to fill (use a scratch folder!)")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    use_data_dir(args.data_dir)
    from fastapi.testclient import TestClient

    from app.main import app

    rng = np.random.default_rng(args.seed)
    tmp = Path(tempfile.mkdtemp(prefix="synthetic-"))
    with TestClient(app) as client:
        for i in range(1, args.matches + 1):
            offset = float(rng.uniform(2, 5))
            duration = offset + 160
            gw, gh = int(rng.integers(52, 72)), int(rng.integers(40, 56))
            gx, gy = int(rng.integers(120, W - 120 - gw)), int(rng.integers(95, 130))
            alliance = random.Random(i).choice(["red", "blue"])
            events = plan_events(rng, offset)
            video = tmp / f"synthetic_{i}.mp4"
            render(video, rng, offset, duration, (gx, gy, gw, gh), events, alliance)

            m = client.post("/api/matches", json={
                "team_number": 16311, "match_label": f"S{i}", "alliance": alliance,
                "competition_name": SYNTHETIC_COMPETITION,
                "notes": "Generated by ml/make_synthetic.py to test the AI pipeline. Not a real match."}).json()
            with video.open("rb") as fh:
                client.post(f"/api/matches/{m['id']}/video", files={"file": (video.name, fh, "video/mp4")}).raise_for_status()
            # The goal box a person would draw: close, but not pixel-perfect.
            j = lambda v: v * (1 + rng.uniform(-0.08, 0.08))  # noqa: E731
            roi = {"x": max(0.0, j(gx) / W), "y": max(0.0, j(gy) / H), "w": j(gw) / W, "h": j(gh) / H}
            client.patch(f"/api/matches/{m['id']}", json={
                "start_offset": round(offset, 2), "goal_rois": [roi], "training_ready": True}).raise_for_status()
            n_scores = 0
            for kind, t in events:
                if kind == "roll":
                    continue
                tag_time = t + float(np.clip(rng.normal(0.25, 0.08), 0.05, 0.5))  # human reaction delay
                client.post(f"/api/matches/{m['id']}/actions",
                            json={"event_type": kind, "video_time": round(tag_time, 2)}).raise_for_status()
                n_scores += kind == "score"
            video.unlink()
            print(f"  synthetic match S{i}: {n_scores} scores, {sum(k == 'miss' for k, _ in events)} misses")
    print(f"Created {args.matches} synthetic matches in {args.data_dir}")


if __name__ == "__main__":
    sys.exit(main())
