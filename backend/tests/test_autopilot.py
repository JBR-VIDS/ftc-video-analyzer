"""The automatic pipeline, on small synthetic recordings."""
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app import autopilot, timing
from app.main import app
from app.seasons import Season, get_season
from tests.synth import RATE, make_audio, make_video

cv2 = pytest.importorskip("cv2")
CUES = [30, 38.9, 158]


def onsets_for(beeps, length, seed=0, claps=()):
    import wave

    import numpy as np

    from pathlib import Path
    import tempfile

    p = Path(tempfile.mkdtemp()) / "a.wav"
    make_audio(p, length, beeps, seed, claps)
    with wave.open(str(p)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype("float32") / 32768
    return timing.find_onsets(x, RATE)


def test_timing_finds_start_from_field_sounds_despite_claps():
    start = 41.3
    beeps = [start + c for c in CUES]
    found = timing.fit_schedule(onsets_for(beeps, 215, claps=[5, 20.5, 77, 100, 140]), CUES)
    assert found and abs(found["start"] - start) < 0.6
    assert found["matched"] == 3 and found["confidence"] == 1.0


def test_timing_survives_missing_sounds_and_distractor_beep():
    start = 12.0
    beeps = [start + 30, start + 158, 3.0, 90.0]  # TeleOp-start sound missed, two stray beeps
    found = timing.fit_schedule(onsets_for(beeps, 190), CUES)
    assert found and abs(found["start"] - start) < 0.6 and found["matched"] == 2


def test_timing_gives_up_on_unrelated_sounds():
    assert timing.fit_schedule(onsets_for([10, 17, 60.5], 100), CUES) is None


def short_season() -> Season:
    s = get_season("biobuzz-2026")
    return s.model_copy(update={
        "sound_cues": [6, 9, 18],
        "periods": [p.model_copy(update={"start": a, "end": b}) for p, (a, b) in
                    zip(s.periods, [(0, 6), (6, 8), (8, 18)])],
    })


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(autopilot, "get_season", lambda key: short_season())
    monkeypatch.setattr(autopilot.official, "lookup", lambda *a, **k: {"status": "unavailable", "reason": "offline (test)"})
    monkeypatch.setattr(autopilot.clock, "ocr_available", lambda: False)  # synthetic video has no clock
    with TestClient(app) as c:
        yield c


def upload(client, path):
    with open(path, "rb") as f:
        r = client.post("/api/matches", json={"team_number": 4242, "match_label": "Q1", "alliance": "red"})
        mid = r.json()["id"]
        client.post(f"/api/matches/{mid}/video", files={"file": ("m.mp4", f, "video/mp4")})
    return mid


def test_full_pipeline_sets_start_and_measures_activity(client, tmp_path):
    start = 9.0
    video = make_video(tmp_path / "m.mp4", 32, (start, start + 20), beeps=[start + c for c in [6, 9, 18]])
    mid = upload(client, video)
    assert client.get(f"/api/matches/{mid}").json()["analysis_status"] == "queued"  # queued by the upload itself
    autopilot.run_pipeline(mid)

    a = client.get(f"/api/matches/{mid}/analysis").json()
    assert a["status"] == "done", a
    r = a["result"]
    assert r["timing"]["method"] == "audio" and abs(r["timing"]["start"] - start) < 0.4
    assert a["start_source"] == "audio"
    assert abs(client.get(f"/api/matches/{mid}").json()["start_offset"] - start) < 0.4
    act = r["activity"]
    assert len(act["heatmap"]) == 9 and len(act["heatmap"][0]) == 16
    pre = act["activity"][: int(5 / act["step_s"])]
    during = act["activity"][int((start + 3) / act["step_s"]): int((start + 15) / act["step_s"])]
    assert sum(during) / len(during) > 5 * (sum(pre) / len(pre) + 1e-4)  # robots moving vs empty field
    assert r["scores"]["source"] == "none" and "model" in r["scores"]["reason"]  # honest about the missing model


def test_motion_fallback_when_no_audio(client, tmp_path):
    video = make_video(tmp_path / "n.mp4", 30, (8, 26), beeps=None)
    mid = upload(client, video)
    autopilot.run_pipeline(mid)
    a = client.get(f"/api/matches/{mid}/analysis").json()
    assert a["status"] == "done"
    assert a["result"]["timing"]["method"] == "motion" and abs(a["result"]["timing"]["start"] - 8) < 2.5
    assert any("robots started moving" in w for w in a["result"]["warnings"])


def test_a_persons_match_start_is_never_overwritten(client, tmp_path):
    video = make_video(tmp_path / "p.mp4", 32, (9, 27), beeps=[9 + c for c in [6, 9, 18]])
    mid = upload(client, video)
    client.patch(f"/api/matches/{mid}", json={"start_offset": 2.5})
    autopilot.run_pipeline(mid)
    m = client.get(f"/api/matches/{mid}").json()
    assert m["start_offset"] == 2.5 and m["start_source"] == "manual"


def test_unreadable_video_fails_loudly_not_silently(client, tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(4096))
    mid = upload(client, bad)
    autopilot.run_pipeline(mid)
    a = client.get(f"/api/matches/{mid}/analysis").json()
    assert a["status"] == "failed" and a["error"]


def test_phone_upload_triggers_analysis(client, tmp_path):
    video = make_video(tmp_path / "ph.mp4", 12, (2, 10))
    with open(video, "rb") as f:
        r = client.post("/api/phone/upload", data={"capture_id": uuid.uuid4().hex, "team_number": "4242",
                        "match_label": "Q2", "alliance": "blue"}, files={"file": ("a.mp4", f, "video/mp4")})
    assert r.status_code == 201 and r.json()["analysis_status"] == "queued"


def test_activity_counts_only_the_field_not_spectators(tmp_path):
    """A bright mat in the lower part of the frame; a robot drives on it, a 'spectator' keeps moving above it."""
    import numpy as np

    from app import motion

    path = tmp_path / "f.mp4"
    wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 15, (320, 180))
    for i in range(150):
        t = i / 15
        f = np.full((180, 320, 3), (60, 90, 120), np.uint8)       # brown wood / crowd area
        cv2.rectangle(f, (0, 70), (319, 179), (225, 225, 225), -1)  # the mat
        x = int(20 + 14 * (t % 8))
        cv2.rectangle(f, (int(10 + 30 * abs(np.sin(t * 2))) * 8 % 280, 5), (int(10 + 30 * abs(np.sin(t * 2))) * 8 % 280 + 22, 45),
                      (20, 20, 200), -1)                            # spectator waving about, off the field
        if t > 5:  # robot only moves from 5 s
            cv2.rectangle(f, (x, 110), (x + 24, 140), (30, 30, 30), -1)
        wr.write(f)
    wr.release()
    r = motion.analyze_motion(str(path), 5.0, 5.0)
    assert r["field"]["found_pct"] > 0.9
    pre = sum(r["activity"][1:20]) / 19      # first ~4 s: only the spectator moves
    during = sum(r["activity"][40:140]) / 100
    assert pre < 0.002 and during > 10 * (pre + 1e-4)
