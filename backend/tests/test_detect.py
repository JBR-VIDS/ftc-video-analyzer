"""AI detection plumbing: goal boxes, model install, detection creating unconfirmed tags, review.

Uses a tiny stand-in model (output = clip brightness) and a generated video with one bright
flash, so the expected detection time is known exactly. This tests the plumbing, not accuracy.
"""
import subprocess
import shutil
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.vision import label_windows, make_windows, match_events, pick_events

FIXTURE = Path(__file__).parent / "fixtures" / "tiny_detector.onnx"


# ---------- pure functions ----------

def test_windows_and_labels():
    frames = np.zeros((40, 64, 64, 3), np.uint8)
    times = np.arange(40, dtype=np.float32) / 10
    clips, centers = make_windows(frames, times)
    assert clips.shape == (17, 3, 8, 64, 64) and clips.dtype == np.float32
    assert centers[0] == pytest.approx(0.35)
    labels = label_windows(centers, [2.0], tolerance=0.3, reaction=0.25)  # ball went in at 1.75 s
    assert labels.sum() >= 1 and all(abs(c - 1.75) <= 0.3 for c in centers[labels == 1])


def test_pick_events_keeps_peaks_apart():
    centers = np.arange(0, 10, 0.2, dtype=np.float32)
    probs = np.zeros_like(centers)
    probs[10], probs[11], probs[30] = 0.9, 0.8, 0.7  # two peaks; 0.8 is a shoulder of the first
    events = pick_events(centers, probs, threshold=0.5, min_gap=1.0)
    assert [round(t, 1) for t, _ in events] == [2.0, 6.0]


def test_match_events_scoring():
    m = match_events([1.0, 5.2, 9.0], [1.3, 5.0, 7.0], tolerance=1.0)
    assert m["true_positives"] == 2 and m["false_positives"] == 1 and m["missed"] == 1
    assert m["precision"] == pytest.approx(0.667, abs=1e-3)


# ---------- through the API ----------

@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def flash_video(tmp_path_factory):
    """12 s black video with a 1 s white flash starting at 6.0 s (inside the goal box)."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    path = tmp_path_factory.mktemp("vid") / "flash.mp4"
    subprocess.run([
        "ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=30:d=12",
        "-vf", "drawbox=x=100:y=60:w=120:h=120:color=white:t=fill:enable='between(t,6,7)'",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_detect_flow(client, flash_video):
    m = client.post("/api/matches", json={"team_number": 16311, "match_label": "AI1", "alliance": "red"}).json()
    mid = m["id"]

    # no model / no goal -> clear errors
    client.delete("/api/ai/model")
    assert client.post(f"/api/matches/{mid}/detect").status_code == 409

    with flash_video.open("rb") as f:
        assert client.post(f"/api/matches/{mid}/video", files={"file": ("f.mp4", f, "video/mp4")}).status_code == 200
    assert "Mark the goal" in client.post(f"/api/matches/{mid}/detect").json()["detail"]

    # goal box validation and save
    bad = client.patch(f"/api/matches/{mid}", json={"goal_rois": [{"x": 0.9, "y": 0.1, "w": 0.5, "h": 0.2}]})
    assert bad.status_code == 422
    r = client.patch(f"/api/matches/{mid}", json={"goal_rois": [{"x": 0.3125, "y": 0.25, "w": 0.375, "h": 0.5}],
                                                  "start_offset": 0, "training_ready": True})
    assert r.json()["goal_rois"][0]["w"] == 0.375 and r.json()["training_ready"] is True

    # install the model through the upload endpoint
    assert client.post("/api/ai/model", files={"file": ("x.txt", b"nope", "text/plain")}).status_code == 415
    with FIXTURE.open("rb") as f:
        up = client.post("/api/ai/model", files={"file": ("tiny.onnx", f, "application/octet-stream")})
    assert up.status_code == 200, up.text
    status = client.get("/api/ai/status").json()
    assert status["installed"] and status["meta"]["event_type"] == "score"
    assert status["readiness"]["ready_matches"] >= 1

    # a person already tagged a different score; detection must not duplicate it
    client.post(f"/api/matches/{mid}/actions", json={"event_type": "score", "video_time": 1.0})
    res = client.post(f"/api/matches/{mid}/detect").json()
    assert res["created"] == 1, res
    auto = [a for a in client.get(f"/api/matches/{mid}/actions").json() if a["source"] == "auto"]
    assert len(auto) == 1 and auto[0]["confirmed"] is False and 0 < auto[0]["confidence"] <= 1
    assert 6.0 <= auto[0]["video_time"] <= 7.5  # flash at 6-7 s, plus the reaction shift

    # unconfirmed auto tags don't count in stats
    assert client.get(f"/api/matches/{mid}/stats").json()["overall"]["scored"] == 1
    assert client.get(f"/api/matches/{mid}").json()["auto_pending"] == 1

    # re-running replaces unconfirmed guesses instead of piling them up
    client.post(f"/api/matches/{mid}/detect")
    assert len([a for a in client.get(f"/api/matches/{mid}/actions").json() if a["source"] == "auto"]) == 1

    # confirm all -> counts now
    assert client.post(f"/api/matches/{mid}/auto/confirm-all").json()["confirmed"] == 1
    assert client.get(f"/api/matches/{mid}/stats").json()["overall"]["scored"] == 2

    # a confirmed auto tag survives a re-run, and isn't duplicated
    client.post(f"/api/matches/{mid}/detect")
    assert len([a for a in client.get(f"/api/matches/{mid}/actions").json() if a["source"] == "auto"]) == 1
    client.delete("/api/ai/model")


def test_scoreboard_needs_tesseract(client, flash_video, monkeypatch):
    from app import scoreboard

    m = client.post("/api/matches", json={"team_number": 9225, "match_label": "SB1", "alliance": "blue"}).json()
    with flash_video.open("rb") as f:
        client.post(f"/api/matches/{m['id']}/video", files={"file": ("f.mp4", f, "video/mp4")})
    monkeypatch.setattr(scoreboard, "tesseract_path", lambda: None)
    r = client.post(f"/api/matches/{m['id']}/read-scoreboard")
    assert r.status_code == 503 and "Tesseract" in r.json()["detail"]


def test_scoreboard_rejects_video_without_overlay(client, flash_video):
    from app import scoreboard

    if not scoreboard.tesseract_path():
        pytest.skip("tesseract not installed")
    m = client.post("/api/matches", json={"team_number": 9225, "match_label": "SB2", "alliance": "blue"}).json()
    with flash_video.open("rb") as f:
        client.post(f"/api/matches/{m['id']}/video", files={"file": ("f.mp4", f, "video/mp4")})
    r = client.post(f"/api/matches/{m['id']}/read-scoreboard")
    assert r.status_code == 422 and "official livestream" in r.json()["detail"]
