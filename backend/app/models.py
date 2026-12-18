"""Database tables and API schemas.

Naming: in FTC an "event" is a competition, so the competition table is Competition
and the things you tag on a video are MatchActions.

A Match row here is one team's robot in one match (the robot you're analyzing).
No student names or personal info are stored - teams are identified by number.
"""
from datetime import date, datetime, timezone
from typing import Literal, Optional

from pydantic import field_validator
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------- tables ----------

class Team(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    number: int = Field(index=True, unique=True)
    name: Optional[str] = None


class Competition(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    start_date: Optional[date] = None
    location: Optional[str] = None


class Match(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    team_id: int = Field(foreign_key="team.id", index=True)
    competition_id: Optional[int] = Field(default=None, foreign_key="competition.id", index=True)
    season_key: str
    match_label: str  # e.g. "Q12", "SF1-2", "Practice 3"
    alliance: str  # "red" or "blue"
    notes: Optional[str] = None
    video_path: Optional[str] = None
    video_original_name: Optional[str] = None
    start_offset: Optional[float] = None  # video time (s) when autonomous starts
    created_at: datetime = Field(default_factory=utcnow)
    # Filled in when the video came from the phone recorder app.
    capture_id: Optional[str] = Field(default=None, index=True, unique=True)  # makes retries safe
    recorded_at: Optional[datetime] = None
    camera_moved: Optional[bool] = None  # phone detected movement while recording
    moved_seconds: Optional[float] = None
    # AI: where the goal(s) are in the frame (JSON list of {x, y, w, h} as 0..1 fractions),
    # and whether every scoring attempt in this match has been tagged (needed to train on it).
    goal_rois: Optional[str] = None
    training_ready: bool = False
    # Automatic analysis (see autopilot.py). status: None/"queued"/"running"/"done"/"failed"
    analysis_status: Optional[str] = Field(default=None, index=True)
    analysis_stage: Optional[str] = None
    analysis_error: Optional[str] = None
    analysis_json: Optional[str] = None  # the full result, as JSON
    start_source: Optional[str] = None  # how start_offset was set: "manual", "clock", "audio", "official" or "motion"
    # Tied to the official result once found (lets the season view join video analysis with FTCScout data)
    event_code: Optional[str] = Field(default=None, index=True)
    official_desc: Optional[str] = None  # e.g. "Q-4"
    played_at: Optional[datetime] = None  # official start time (UTC)
    metrics_json: Optional[str] = None  # everything measured for this match, flat (see metrics.py)
    import_key: Optional[str] = Field(default=None, index=True)  # file name + size: importing the same file twice is a no-op


class MatchAction(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    match_id: int = Field(foreign_key="match.id", index=True)
    event_type: str
    video_time: float  # seconds into the video file
    # "manual" (a person), "auto" (AI model suggestion), "scoreboard" (livestream overlay),
    # or "autopilot" (detected and accepted automatically, no person involved)
    source: str = "manual"
    confidence: Optional[float] = None  # only for auto-detected actions
    confirmed: bool = True  # auto actions start unconfirmed until a human checks them
    note: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)


# ---------- API schemas ----------

class MatchCreate(SQLModel):
    team_number: int = Field(ge=1, le=99999)
    team_name: Optional[str] = Field(default=None, max_length=80)
    competition_name: Optional[str] = Field(default=None, max_length=120)
    match_label: str = Field(min_length=1, max_length=40)
    alliance: Literal["red", "blue"]
    season_key: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("match_label", "competition_name", "team_name")
    @classmethod
    def strip(cls, v):
        return v.strip() if isinstance(v, str) else v


class GoalRoi(SQLModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0.01, le=1)
    h: float = Field(gt=0.01, le=1)

    @field_validator("w")
    @classmethod
    def fits_x(cls, v, info):
        if info.data.get("x", 0) + v > 1.0001:
            raise ValueError("goal box runs off the right edge")
        return v

    @field_validator("h")
    @classmethod
    def fits_y(cls, v, info):
        if info.data.get("y", 0) + v > 1.0001:
            raise ValueError("goal box runs off the bottom edge")
        return v


class MatchUpdate(SQLModel):
    match_label: Optional[str] = Field(default=None, min_length=1, max_length=40)
    alliance: Optional[Literal["red", "blue"]] = None
    notes: Optional[str] = Field(default=None, max_length=2000)
    start_offset: Optional[float] = Field(default=None, ge=0)
    competition_name: Optional[str] = Field(default=None, max_length=120)
    goal_rois: Optional[list[GoalRoi]] = Field(default=None, max_length=4)
    training_ready: Optional[bool] = None


class MatchRead(SQLModel):
    id: int
    team_number: int
    team_name: Optional[str]
    competition_name: Optional[str]
    season_key: str
    match_label: str
    alliance: str
    notes: Optional[str]
    has_video: bool
    video_original_name: Optional[str]
    start_offset: Optional[float]
    action_count: int
    created_at: datetime
    source: str  # "phone" (recorder app) or "upload"
    recorded_at: Optional[datetime] = None
    camera_moved: Optional[bool] = None
    moved_seconds: Optional[float] = None
    goal_rois: list[dict] = []
    training_ready: bool = False
    auto_pending: int = 0  # auto-detected tags waiting for a person to confirm
    analysis_status: Optional[str] = None
    analysis_stage: Optional[str] = None
    start_source: Optional[str] = None


class ActionCreate(SQLModel):
    event_type: str
    video_time: float = Field(ge=0)
    note: Optional[str] = Field(default=None, max_length=500)


class ActionUpdate(SQLModel):
    event_type: Optional[str] = None
    video_time: Optional[float] = Field(default=None, ge=0)
    note: Optional[str] = Field(default=None, max_length=500)
    confirmed: Optional[bool] = None
