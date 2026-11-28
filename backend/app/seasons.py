"""Season configs: the rules for a specific FTC game live in JSON, not in code.

Add a new game by dropping a new JSON file into backend/seasons/.
"""
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, model_validator

SEASONS_DIR = Path(os.environ.get("FTC_SEASONS_DIR", Path(__file__).resolve().parent.parent / "seasons"))


class Period(BaseModel):
    key: str
    label: str
    start: float
    end: float
    active: bool = True  # False for periods where robots aren't playing (e.g. transition)


class EventType(BaseModel):
    key: str
    label: str
    shortcut: str = Field(min_length=1, max_length=1)
    attempt: bool = False  # counts as a scoring attempt
    success: bool = False  # counts as a successful attempt
    points: Optional[float] = None  # None = not configured yet
    color: str = "#888888"


class Season(BaseModel):
    key: str
    name: str
    verified: bool = False
    note: str = ""
    periods: list[Period]
    inactivity_threshold_s: float = 8
    event_types: list[EventType]

    @model_validator(mode="after")
    def check_consistency(self):
        keys = [e.key for e in self.event_types]
        if len(keys) != len(set(keys)):
            raise ValueError(f"{self.key}: duplicate event type keys")
        shortcuts = [e.shortcut.lower() for e in self.event_types]
        if len(shortcuts) != len(set(shortcuts)):
            raise ValueError(f"{self.key}: duplicate keyboard shortcuts")
        reserved = {" ", ",", ".", "k", "j", "l", "o"}
        clash = reserved.intersection(shortcuts)
        if clash:
            raise ValueError(f"{self.key}: shortcuts {clash} are reserved for video controls")
        for e in self.event_types:
            if e.success and not e.attempt:
                raise ValueError(f"{self.key}: '{e.key}' is a success but not an attempt")
        prev_end = 0.0
        for p in self.periods:
            if p.end <= p.start or p.start < prev_end:
                raise ValueError(f"{self.key}: periods must be in order and not overlap")
            prev_end = p.end
        return self

    @property
    def match_length(self) -> float:
        return self.periods[-1].end

    def event_type(self, key: str) -> Optional[EventType]:
        return next((e for e in self.event_types if e.key == key), None)


@lru_cache
def load_seasons() -> dict[str, Season]:
    seasons = {}
    for path in sorted(SEASONS_DIR.glob("*.json")):
        season = Season.model_validate_json(path.read_text())
        seasons[season.key] = season
    if not seasons:
        raise RuntimeError(f"No season configs found in {SEASONS_DIR}")
    return seasons


def get_season(key: str) -> Optional[Season]:
    return load_seasons().get(key)


def default_season_key() -> str:
    return sorted(load_seasons())[-1]
