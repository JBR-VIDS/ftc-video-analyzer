import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def new_match(client, **overrides):
    body = {"team_number": 16311, "competition_name": "Test Qualifier", "match_label": "Q1",
            "alliance": "red", **overrides}
    r = client.post("/api/matches", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_full_flow(client):
    m = new_match(client)
    assert m["team_number"] == 16311 and m["has_video"] is False

    # upload a (fake) video and check range requests work, since the browser needs them to seek
    data = bytes(range(256)) * 4096  # 1 MB
    r = client.post(f"/api/matches/{m['id']}/video", files={"file": ("q1.mp4", data, "video/mp4")})
    assert r.status_code == 200 and r.json()["has_video"]
    r = client.get(f"/api/matches/{m['id']}/video", headers={"Range": "bytes=100-199"})
    assert r.status_code == 206
    assert r.content == data[100:200]

    # set match start, tag actions
    assert client.patch(f"/api/matches/{m['id']}", json={"start_offset": 10}).json()["start_offset"] == 10
    for t, kind in [(15, "score"), (22, "miss"), (55, "score"), (70, "score")]:
        assert client.post(f"/api/matches/{m['id']}/actions",
                           json={"event_type": kind, "video_time": t}).status_code == 201

    stats = client.get(f"/api/matches/{m['id']}/stats").json()
    assert stats["by_period"]["auto"]["attempts"] == 2
    assert stats["by_period"]["teleop"]["scored"] == 2
    assert stats["overall"]["success_rate"] == 0.75

    # edit and delete an action
    actions = client.get(f"/api/matches/{m['id']}/actions").json()
    miss = next(a for a in actions if a["event_type"] == "miss")
    assert client.patch(f"/api/actions/{miss['id']}", json={"event_type": "score"}).status_code == 200
    assert client.delete(f"/api/actions/{actions[-1]['id']}").status_code == 204
    stats = client.get(f"/api/matches/{m['id']}/stats").json()
    assert stats["overall"]["scored"] == 3 and stats["overall"]["attempts"] == 3

    # exports
    csv_text = client.get(f"/api/matches/{m['id']}/export.csv").text
    assert csv_text.splitlines()[0].startswith("match_id,team_number")
    assert len(csv_text.strip().splitlines()) == 4  # header + 3 actions
    j = client.get(f"/api/matches/{m['id']}/export.json").json()
    assert j["actions"][0]["period"] == "auto" and j["actions"][0]["match_time_s"] == 5.0

    # team summary
    new_match(client, match_label="Q2")
    summary = client.get("/api/teams/16311/summary").json()
    assert len(summary["matches"]) >= 2

    # delete removes it
    assert client.delete(f"/api/matches/{m['id']}").status_code == 204
    assert client.get(f"/api/matches/{m['id']}").status_code == 404


def test_validation(client):
    m = new_match(client, match_label="Q9")
    assert client.post(f"/api/matches/{m['id']}/actions",
                       json={"event_type": "teleport", "video_time": 3}).status_code == 422
    assert client.post("/api/matches", json={"team_number": 1, "match_label": "Q1",
                                             "alliance": "green"}).status_code == 422
    r = client.post(f"/api/matches/{m['id']}/video", files={"file": ("notes.txt", b"hi", "text/plain")})
    assert r.status_code == 415
    assert client.get("/api/matches/99999").status_code == 404
