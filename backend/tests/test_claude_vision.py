import json

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c

from app import claude_vision as vision, settings


def test_key_is_never_returned_by_the_api(client):
    r = client.put("/api/settings", json={"anthropic_key": "sk-ant-test-123"})
    assert r.status_code == 200
    body = r.json()
    assert body["has_anthropic_key"] is True and "sk-ant" not in json.dumps(body)
    assert "sk-ant" not in json.dumps(client.get("/api/settings").json())
    client.put("/api/settings", json={"anthropic_key": ""})
    assert client.get("/api/settings").json()["has_anthropic_key"] is False


def test_reply_parsing_is_strict():
    assert vision.parse_reply('Sure! {"clock": "1:30", "red": 36, "blue": 26}') == {"clock": 90, "red": 36, "blue": 26}
    assert vision.parse_reply('{"clock": null, "red": 9999, "blue": null}') == {"clock": None, "red": None, "blue": None}
    assert vision.parse_reply("no idea") is None


def test_no_key_means_no_call(monkeypatch):
    settings.save({"anthropic_key": ""})
    called = []
    assert vision.read_scoreboard(b"x", post=lambda *a: called.append(1)) is None and not called


def test_read_scoreboard_with_key(monkeypatch):
    settings.save({"anthropic_key": "k"})
    try:
        sent = {}
        def fake(body, key):
            sent["body"], sent["key"] = body, key
            return {"content": [{"type": "text", "text": '{"clock":"0:04","red":56,"blue":46}'}]}
        got = vision.read_scoreboard(b"jpg", post=fake)
        assert got == {"clock": 4, "red": 56, "blue": 46} and sent["key"] == "k"
        assert sent["body"]["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"
    finally:
        settings.save({"anthropic_key": ""})


def test_live_frames_update_the_live_view(client, monkeypatch):
    import cv2
    import numpy as np

    from app import autopilot, live

    r = client.post("/api/matches", json={"team_number": 4242, "match_label": "Q1", "alliance": "red"})
    assert r.status_code < 300
    mid = r.json()["id"]
    seq = iter([{"clock": 150, "bar": {"red": 0, "blue": 0, "red_teams": [], "blue_teams": []}},
                {"clock": 149, "bar": {"red": 0, "blue": 0, "red_teams": [], "blue_teams": []}},
                {"clock": 120, "bar": {"red": 16, "blue": 0, "red_teams": [], "blue_teams": []}},
                {"clock": 119, "bar": {"red": 16, "blue": 0, "red_teams": [], "blue_teams": []}}])
    monkeypatch.setattr(live, "analyze_frame", lambda frame, st: next(seq))
    ok, jpg = cv2.imencode(".jpg", np.zeros((40, 60, 3), np.uint8))
    for t in (1, 2, 31, 32):
        r = client.post(f"/api/live/{mid}/frame?t={t}", content=jpg.tobytes())
        assert r.status_code == 200
    state = client.get(f"/api/live/{mid}").json()
    assert state["streaming"] and state["live"]["red"] == 16 and state["live"]["clock"] == 119
    fin = client.post(f"/api/live/{mid}/finish").json()
    assert fin["frames"] == 4 and fin["summary"]["red"]["last"] == 16
    assert not client.get(f"/api/live/{mid}").json()["streaming"]
    assert client.post(f"/api/live/{mid}/frame", content=b"").status_code == 400


def test_live_clock_ignores_a_misread_and_counts_down():
    from app import live
    st = {}
    assert live.smooth_clock(st, 150, 0) == 150
    assert live.smooth_clock(st, 148, 2) == 148
    assert live.smooth_clock(st, 2, 3) == 147      # a lone misread ("2") is ignored
    assert live.smooth_clock(st, None, 5) == 145    # no reading: keeps counting down
    assert live.smooth_clock(st, 69, 6) == 144     # first sight of a jump: not yet believed
    assert live.smooth_clock(st, 69, 7) == 69      # confirmed twice: the field really jumped
