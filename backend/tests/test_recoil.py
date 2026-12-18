import json
from pathlib import Path

import pytest
from sqlmodel import Session

from app import recoil
from app.db import engine, init_db

FIX = json.loads((Path(__file__).parent / "fixtures" / "ftcscout_team_16311.json").read_text())


@pytest.fixture(autouse=True, scope="module")
def _tables():
    init_db()


def test_compile_uses_every_official_match_even_without_video():
    fetch = lambda q, v: {"teamByNumber": FIX}  # noqa: E731
    with Session(engine) as s:
        out = recoil.compile_team(s, 16311, fetch=fetch)
    assert out["team"] == 16311 and out["name"] == "ViperBots Recoil"
    played = [r for r in out["rows"] if "score" in r["metrics"]]
    assert out["summary"]["matches"] == len(played) >= 2
    assert out["summary"]["wins"] + out["summary"]["losses"] + out["summary"]["ties"] == len(played)
    q4 = next(r for r in out["rows"] if r["match"] == "Q4")
    assert q4["metrics"]["score"] == 75 and q4["metrics"]["opp_score"] == 57 and q4["alliance"] == "red"
    assert q4["partners"] == [11503] and 24153 in q4["opponents"]
    assert out["coverage"]["played"] == len(played)
    assert any(b["key"] == "auto_points" for b in out["breakdown"])
    assert out["partners"] and out["opponents"]


def test_csv_export_has_a_row_per_match(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setattr(recoil.metrics.official, "fetch_team", lambda team, year, fetch=None: FIX)
    with TestClient(app) as c:
        r = c.get("/api/recoil.csv")
        assert r.status_code == 200 and "recoil-16311" in r.headers["content-disposition"]
        lines = r.text.strip().splitlines()
        assert lines[0].startswith("event,match") and len(lines) >= 3
        assert c.get("/api/recoil").json()["team"] == 16311
