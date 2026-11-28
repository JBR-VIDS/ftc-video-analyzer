"""The phone recorder's connection: pairing code, network restrictions, uploads, retries."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app

PHONE_ADDR = ("192.168.4.23", 50123)  # pretend to be a phone on the venue Wi-Fi
VIDEO = b"\x00\x00\x00\x18ftypmp42" + bytes(4096)


@pytest.fixture(scope="module")
def laptop():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def phone():
    with TestClient(app, client=PHONE_ADDR) as c:
        yield c


def form(**overrides):
    data = {"capture_id": uuid.uuid4().hex, "team_number": "16311", "match_label": "Q7",
            "alliance": "blue", "competition_name": "League Meet 2",
            "recorded_at": "2026-12-05T10:31:00-06:00", "camera_moved": "false", "moved_seconds": "0"}
    data.update(overrides)
    return data


def test_network_devices_cannot_reach_dashboard_or_data(phone, laptop):
    token = laptop.get("/api/phone/pairing").json()["token"]
    for path in ["/api/matches", "/api/phone/pairing", "/api/export/all.json", "/"]:
        r = phone.get(path, headers={"X-Pair-Token": token})
        assert r.status_code == 403, path


def test_pairing_code_required(phone, laptop):
    assert phone.get("/api/phone/ping").status_code == 401
    assert phone.get("/api/phone/ping", headers={"X-Pair-Token": "wrong"}).status_code == 401
    token = laptop.get("/api/phone/pairing").json()["token"]
    r = phone.get("/api/phone/ping", headers={"X-Pair-Token": token})
    assert r.status_code == 200 and r.json()["ok"]


def test_upload_creates_match_and_retry_is_idempotent(phone, laptop):
    token = laptop.get("/api/phone/pairing").json()["token"]
    data = form(camera_moved="true", moved_seconds="3.5")
    files = {"file": ("rec.mp4", VIDEO, "video/mp4")}
    r = phone.post("/api/phone/upload", data=data, files=files, headers={"X-Pair-Token": token})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["source"] == "phone" and m["has_video"] and m["camera_moved"] is True
    assert m["moved_seconds"] == 3.5 and m["team_number"] == 16311

    # same capture_id again (phone lost the response and retried) -> same match, no duplicate
    r2 = phone.post("/api/phone/upload", data=data, files=files, headers={"X-Pair-Token": token})
    assert r2.json()["id"] == m["id"]
    ids = [x["id"] for x in laptop.get("/api/matches").json()]
    assert ids.count(m["id"]) == 1

    # the laptop can play it back
    assert laptop.get(f"/api/matches/{m['id']}/video").content == VIDEO


def test_reset_invalidates_old_code(phone, laptop):
    old = laptop.get("/api/phone/pairing").json()["token"]
    new = laptop.post("/api/phone/pairing/reset").json()["token"]
    assert new != old
    assert phone.get("/api/phone/ping", headers={"X-Pair-Token": old}).status_code == 401
    assert phone.get("/api/phone/ping", headers={"X-Pair-Token": new}).status_code == 200


def test_upload_validation(phone, laptop):
    token = laptop.get("/api/phone/pairing").json()["token"]
    r = phone.post("/api/phone/upload", data=form(alliance="green"),
                   files={"file": ("rec.mp4", VIDEO, "video/mp4")}, headers={"X-Pair-Token": token})
    assert r.status_code == 422
    r = phone.post("/api/phone/upload", data=form(),
                   files={"file": ("rec.txt", b"x", "text/plain")}, headers={"X-Pair-Token": token})
    assert r.status_code == 415
    # a rejected upload must not leave an empty match behind
    assert all(m["has_video"] for m in laptop.get("/api/matches").json() if m["source"] == "phone")
