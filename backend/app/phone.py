"""Phone recorder connection.

The laptop app listens on the local network so the Android recorder can send videos to it.
Security model (simple, but real):
  - Requests from this computer (localhost) can use everything.
  - Requests from any other device can ONLY use /api/phone/ping and /api/phone/upload,
    and only with the pairing code shown on the laptop. The dashboard and your data are
    never reachable from the network.
"""
import secrets
import socket
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from sqlmodel import Session, select

from pathlib import Path

from .api import VIDEO_TYPES, _get_or_create_competition, _get_or_create_team, _read, save_video
from .db import DATA_DIR, get_session
from .models import Match, MatchRead
from .seasons import default_season_key, get_season

router = APIRouter(prefix="/api/phone")

TOKEN_FILE = DATA_DIR / "pairing_code.txt"
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
PHONE_PATHS = {"/api/phone/ping", "/api/phone/upload"}


def get_token() -> str:
    if TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text().strip()
        if token:
            return token
    return reset_token()


def reset_token() -> str:
    token = secrets.token_urlsafe(9)  # 12 characters
    TOKEN_FILE.write_text(token)
    return token


def is_local(request: Request) -> bool:
    return bool(request.client) and request.client.host in LOCAL_HOSTS


def check_network_access(request: Request) -> Optional[tuple[int, str]]:
    """Returns (status, message) if a request must be refused, else None."""
    if is_local(request):
        return None
    if request.url.path not in PHONE_PATHS:
        return 403, "Only the phone recorder can connect from the network."
    supplied = request.headers.get("x-pair-token", "")
    if not secrets.compare_digest(supplied, get_token()):
        return 401, "Wrong pairing code. Re-scan the QR code on the laptop."
    return None


def lan_addresses() -> list[str]:
    """Best guess at this computer's addresses on the local network."""
    found = []
    try:  # the address used for the default route (no packet is actually sent)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    seen, result = set(), []
    for ip in found:
        if ip not in seen and not ip.startswith("127."):
            seen.add(ip)
            result.append(ip)
    return result


# ---------- routes used by the laptop UI (localhost only, enforced by the guard) ----------

@router.get("/pairing")
def pairing(request: Request):
    port = request.url.port or 8765
    addresses = lan_addresses()
    return {
        "token": get_token(),
        "port": port,
        "addresses": addresses,
        "urls": [f"http://{ip}:{port}" for ip in addresses],
    }


@router.post("/pairing/reset")
def pairing_reset():
    return {"token": reset_token()}


# ---------- routes used by the phone ----------

@router.get("/ping")
def ping():
    return {"ok": True, "app": "FTC Video Analyzer", "default_season": default_season_key()}


@router.post("/upload", response_model=MatchRead, status_code=201)
async def phone_upload(
    file: UploadFile,
    capture_id: str = Form(min_length=8, max_length=64),
    team_number: int = Form(ge=1, le=99999),
    match_label: str = Form(min_length=1, max_length=40),
    alliance: Literal["red", "blue"] = Form(),
    competition_name: Optional[str] = Form(default=None, max_length=120),
    season_key: Optional[str] = Form(default=None),
    recorded_at: Optional[datetime] = Form(default=None),
    camera_moved: Optional[bool] = Form(default=None),
    moved_seconds: Optional[float] = Form(default=None, ge=0),
    session: Session = Depends(get_session),
):
    # If the phone retries after a dropped connection, don't create a duplicate match.
    existing = session.exec(select(Match).where(Match.capture_id == capture_id)).first()
    if existing and existing.video_path:
        return _read(session, existing)

    if Path(file.filename or "").suffix.lower() not in VIDEO_TYPES:
        raise HTTPException(415, "Unsupported video file type")
    season_key = season_key or default_season_key()
    if not get_season(season_key):
        raise HTTPException(422, f"Unknown season '{season_key}'")

    if existing:  # earlier attempt created the match but the video didn't finish
        match = existing
    else:
        team = _get_or_create_team(session, team_number, None)
        comp = _get_or_create_competition(session, (competition_name or "").strip() or None)
        match = Match(
            team_id=team.id, competition_id=comp.id if comp else None, season_key=season_key,
            match_label=match_label.strip(), alliance=alliance, capture_id=capture_id,
            recorded_at=recorded_at, camera_moved=camera_moved, moved_seconds=moved_seconds,
        )
        session.add(match)
        session.commit()
        session.refresh(match)

    await save_video(session, match, file)
    return _read(session, match)
