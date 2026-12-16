"""Season growth tracking, hands-free import, settings."""
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import autopilot, inbox, metrics, official, settings
from app.db import engine, init_db
from app.main import app
from tests.synth import make_video
from tests.test_autopilot import short_season

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "ftcscout_team_16311.json").read_text())


def alliance_scores(total, auto, penalties=0):
    return {"totalPoints": total, "totalPointsNp": total, "autoPoints": auto, "dcPoints": total - auto, "penaltyPointsByOpp": 0,
            "penaltyPointsCommitted": penalties, "autoLeavePoints": 6, "autoParkPoints": 0, "autoHivePoints": max(0, auto - 6),
            "dcHivePoints": total - auto - 10, "dcFlowerPoints": 0, "dcGardenPoints": 0, "dcParkPoints": 10, "tips": 1,
            "swarmRp": 0, "pollinator1Rp": 1 if total > 60 else 0, "pollinator2Rp": 0, "minorsCommitted": 1, "majorsCommitted": 0}


def season_payload(team=7777):
    """Two events, 8 matches: scores climb from ~35 to ~95, penalties fall, opponents stay ~60."""
    events = []
    for e, (code, start, base) in enumerate([("EV1", "2026-11-01", 0), ("EV2", "2026-12-12", 4)]):
        matches = []
        for i in range(4):
            n = base + i
            mine = 35 + n * 9
            matches.append({"alliance": "Red", "station": "One", "match": {
                "matchNum": i + 1, "series": 0, "tournamentLevel": "Quals", "description": f"Q-{i + 1}", "hasBeenPlayed": True,
                "actualStartTime": f"{start}T{10 + i}:00:00.000Z", "postResultTime": None,
                "teams": [{"teamNumber": team, "alliance": "Red", "station": "One"}, {"teamNumber": 1, "alliance": "Red", "station": "Two"},
                          {"teamNumber": 2, "alliance": "Blue", "station": "One"}, {"teamNumber": 3, "alliance": "Blue", "station": "Two"}],
                "scores": {"red": alliance_scores(mine, 10 + n * 2, penalties=max(0, 6 - n)), "blue": alliance_scores(60, 15)}}})
        events.append({"eventCode": code, "event": {"name": f"Event {e + 1}", "start": start, "end": start, "timezone": "UTC"},
                       "stats": {"rank": 12 - e * 5, "rp": 2.0 + e, "wins": 1 + e * 2, "losses": 3 - e * 2, "ties": 0, "qualMatchesPlayed": 4,
                                 "opr": {"totalPoints": 30.0 + e * 25, "autoPoints": 5.0, "dcPoints": 25.0 + e * 25}, "avg": None},
                       "matches": matches})
    return {"number": team, "name": "Test Team", "quickStats": {"tot": {"value": 55.0, "rank": 100}, "count": 5000}, "events": events}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(autopilot, "get_season", lambda key: short_season())
    monkeypatch.setattr(autopilot.clock, "ocr_available", lambda: False)
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True, scope="module")
def _tables():
    init_db()


def test_official_metrics_of_a_real_match():
    row = FIXTURE["events"][0]["matches"][0]  # Q4: red (us) 75, blue 57
    m = metrics.official_metrics(row)
    assert m["score"] == 75 and m["opp_score"] == 57 and m["margin"] == 18 and m["win"] == 1.0
    assert m["auto_points"] == 16 and m["teleop_points"] == 59 and m["auto_park"] == 10 and m["park_endgame"] == 10


def test_growth_detects_improvement_and_direction_awareness(monkeypatch):
    official._cache.clear()
    with Session(engine) as session:
        ov = metrics.overview(session, 7777, fetch=lambda q, v: {"teamByNumber": season_payload()})
    assert ov["counts"]["matches"] == 8 and [r["match"] for r in ov["rows"]][:2] == ["Q1", "Q2"]
    g = ov["growth"]
    assert g["score"]["verdict"] == "improving" and g["score"]["late"] > g["score"]["early"] + 20
    assert g["score"]["slope_per_match"] == pytest.approx(9.0, abs=0.01)
    assert g["penalties_given"]["verdict"] == "improving"  # going down is good for this one
    assert g["opp_score"]["verdict"] == "info" and g["win"]["verdict"] in ("improving", "steady")
    assert [e["rank"] for e in ov["events"]] == [12, 7] and ov["events"][1]["opr"] > ov["events"][0]["opr"]
    assert ov["events"][1]["avg_score"] > ov["events"][0]["avg_score"]


def test_growth_needs_enough_matches():
    rows = [{"metrics": {"score": 50.0}}] * 3
    assert metrics.growth(rows) == {}


def test_overview_offline_falls_back_to_stored_data():
    official._cache.clear()

    def boom(q, v):
        raise OSError("offline")

    with Session(engine) as session:
        ov = metrics.overview(session, 8888, fetch=boom)
    assert ov["offline"] and ov["rows"] == [] and ov["events"] == []


def test_settings_and_team_inference(client, tmp_path):
    assert client.put("/api/settings", json={"our_team": 16311}).json()["team"] == 16311
    assert client.put("/api/settings", json={"our_team": 0}).status_code == 422
    watch = tmp_path / "videos"
    assert client.put("/api/settings", json={"watch_dir": str(watch)}).json()["watch_dir"] == str(watch) and watch.is_dir()


def found(label="Q-4"):
    return official.summarize({"eventCode": "USTXCEBHM2", "event": FIXTURE["events"][0]["event"]}, FIXTURE["events"][0]["matches"][0],
                              "recording time", [], 16311, 2026)


def test_dropped_video_is_imported_analyzed_and_labelled_by_itself(client, tmp_path, monkeypatch):
    monkeypatch.setattr(autopilot.official, "lookup", lambda *a, **k: found())
    settings.save({"our_team": 16311, "watch_dir": str(tmp_path / "inbox")})
    inbox_dir = tmp_path / "inbox"
    inbox_dir.mkdir()
    video = make_video(tmp_path / "PXL_20261212_195336837.mp4", 24, (6, 22), beeps=None)
    shutil.copy(video, inbox_dir / "PXL_20261212_195336837.mp4")
    seen: dict = {}
    assert inbox.scan_once(seen) == 0  # first sight: might still be copying
    assert inbox.scan_once(seen) == 1  # size unchanged: import it
    assert inbox.scan_once(seen) == 0 and not list(inbox_dir.iterdir())
    mid = client.get("/api/matches").json()[0]["id"]
    autopilot.run_pipeline(mid)
    a0 = client.get(f"/api/matches/{mid}/analysis").json()
    assert a0["status"] == "done", a0
    m = client.get(f"/api/matches/{mid}").json()
    assert m["match_label"] == "Q4" and m["alliance"] == "red" and m["competition_name"] == "CTX Blackjack Hearts League Meet 2"
    a = client.get(f"/api/matches/{mid}/analysis").json()
    flat = a["result"]["metrics"]
    assert flat["score"] == 75 and flat["margin"] == 18 and "activity_teleop" in flat
    assert not any("You entered" in w for w in a["result"]["warnings"])  # nobody entered anything
    # importing the same file again does nothing
    shutil.copy(video, inbox_dir / "PXL_20261212_195336837.mp4")
    inbox.scan_once({}); inbox.scan_once({})
    same = [x for x in client.get("/api/matches").json() if x["video_original_name"] == "PXL_20261212_195336837.mp4"]
    assert len(same) == 1


def test_drag_and_drop_upload_queues_each_file(client, tmp_path, monkeypatch):
    monkeypatch.setattr(autopilot.official, "lookup", lambda *a, **k: {"status": "unavailable", "reason": "offline"})
    settings.save({"our_team": 16311})
    v = make_video(tmp_path / "a.mp4", 10, (2, 8))
    with open(v, "rb") as f1, open(v, "rb") as f2:
        r = client.post("/api/inbox/upload", files=[("files", ("a.mp4", f1, "video/mp4")), ("files", ("notes.txt", f2, "text/plain"))])
    res = r.json()["results"]
    assert res[0]["ok"] and not res[1]["ok"]
    assert client.get(f"/api/matches/{res[0]['match_id']}").json()["analysis_status"] == "queued"
