"""Official match results from FTCScout (https://ftcscout.org), which republishes FIRST's data.

Why: the video can only estimate things; the official scoreboard is the ground truth. With the team
number and when the video was recorded, we find the exact match on FTCScout, so a recording is
tied to its real alliance, partners, scores and score breakdown with nobody typing anything.
Needs internet on the laptop; when offline the analysis just carries on without it.

Uses FTCScout's public GraphQL API (no key). Be polite: one request per team per few minutes.
"""
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Optional

ENDPOINT = "https://api.ftcscout.org/graphql"
TIMEOUT_S = 20
CACHE_S = 300
_cache: dict = {}

_SCORE_FIELDS = ("autoPoints dcPoints totalPoints totalPointsNp penaltyPointsByOpp penaltyPointsCommitted autoLeavePoints "
                 "autoParkPoints autoHivePoints autoHiveTips dcHivePoints dcFlowerPoints dcGardenPoints dcParkPoints tips "
                 "swarmRp pollinator1Rp pollinator2Rp minorsCommitted majorsCommitted minorsByOpp majorsByOpp")
_STAT_FIELDS = "rank rp wins losses ties qualMatchesPlayed opr{totalPoints autoPoints dcPoints} avg{totalPoints autoPoints dcPoints}"


def _query(season: int) -> str:
    # The score breakdown fields are specific to one game (named for its season year).
    return ("query($n:Int!){ teamByNumber(number:$n){ number name "
            "quickStats(season:%d){ tot{value rank} auto{value rank} dc{value rank} eg{value rank} count } "
            "events(season:%d){ eventCode event{ name start end timezone } "
            "stats{ ... on TeamEventStats%d { %s } } matches{ alliance station match{ matchNum series tournamentLevel "
            "description actualStartTime postResultTime hasBeenPlayed teams{ teamNumber alliance station } "
            "scores{ ... on MatchScores%d { red{ %s } blue{ %s } } } } } } } }"
            % (season, season, season, _STAT_FIELDS, season, _SCORE_FIELDS, _SCORE_FIELDS))


def _post(query: str, variables: dict) -> dict:
    req = urllib.request.Request(ENDPOINT, data=json.dumps({"query": query, "variables": variables}).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "ftc-video-analyzer"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        data = json.loads(resp.read())
    if data.get("errors"):
        raise RuntimeError(data["errors"][0].get("message", "FTCScout returned an error"))
    return data["data"]


def fetch_team(team_number: int, season: int, fetch=None) -> Optional[dict]:
    key = (team_number, season)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    team = (fetch or _post)(_query(season), {"n": team_number})["teamByNumber"]
    _cache[key] = (time.time(), team)
    return team


def parse_label(label: str) -> Optional[tuple[str, int, int]]:
    """'Q12' / 'Q-12' / 'Qualification 12' -> ('Quals', 0, 12); 'SF1-2' -> ('Semis', 1, 2); 'F2' -> ('Finals', 0, 2)."""
    s = label.strip().lower().replace("qualification", "q").replace("match", "").replace(" ", "")
    if m := re.fullmatch(r"q-?(\d+)", s):
        return "Quals", 0, int(m.group(1))
    if m := re.fullmatch(r"(?:sf|semi\w*)-?(\d+)[-m]?(\d+)?", s):
        return "Semis", int(m.group(1)), int(m.group(2) or 1)
    if m := re.fullmatch(r"(?:f|final\w*)-?(\d+)", s):
        return "Finals", 0, int(m.group(1))
    return None


def _t(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _words(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def choose_match(team: dict, label: str, rec_start: Optional[datetime], rec_duration: float,
                 competition: Optional[str]) -> tuple[Optional[dict], Optional[dict], str, list]:
    """Returns (event, team-match row, how it was chosen, warnings)."""
    warnings: list = []
    rows = [(e, m) for e in team.get("events", []) for m in e.get("matches", []) if m["match"].get("hasBeenPlayed", True)]
    if not rows:
        return None, None, "", ["FTCScout has no played matches for this team this season."]

    by_time = None
    if rec_start:
        # The match must have started inside the recording (small slack for a slightly off phone clock).
        slack = timedelta(seconds=90)
        lo, hi = rec_start - slack, rec_start + timedelta(seconds=rec_duration) + slack
        hits = [(e, m) for e, m in rows if (st := _t(m["match"].get("actualStartTime"))) and lo <= st <= hi]
        if hits:
            by_time = min(hits, key=lambda r: abs((_t(r[1]["match"]["actualStartTime"]) - rec_start).total_seconds()))

    parsed = parse_label(label)
    pool = rows
    if competition:  # narrow by event name if it clearly matches
        named = [r for r in rows if len(_words(competition) & _words(r[0]["event"]["name"])) >= 2]
        pool = named or rows
    by_label = None
    if parsed:
        level, series, num = parsed
        for e, m in pool:
            mm = m["match"]
            if mm["tournamentLevel"] == level and mm["matchNum"] == num and (level != "Semis" or mm.get("series") == series):
                if rec_start is None or abs(((_t(e["event"]["start"]).replace(tzinfo=timezone.utc)) - rec_start).days) <= 2:
                    by_label = (e, m)
                    break

    if by_time and by_label and by_time[1]["match"]["description"] != by_label[1]["match"]["description"]:
        warnings.append(f"You entered {label}, but the recording time matches {by_time[1]['match']['description']}: "
                        "using the recording time.")
        by_label = None
    if by_time:
        return by_time[0], by_time[1], "recording time", warnings
    if by_label:
        if rec_start:
            warnings.append("No match started inside the recording's time window; matched by the match number you entered.")
        return by_label[0], by_label[1], "match number", warnings
    return None, None, "", warnings + [f"Couldn't find match '{label}' for this team on FTCScout."]


def summarize(event: dict, row: dict, how: str, warnings: list, team_number: int, season: int) -> dict:
    mm = row["match"]
    scores = mm.get("scores") or {}
    return {
        "status": "found", "source": "FTCScout", "how": how, "warnings": warnings,
        "event": {"code": event["eventCode"], "name": event["event"]["name"],
                  "url": f"https://ftcscout.org/events/{season}/{event['eventCode']}"},
        "match": {"description": mm["description"], "level": mm["tournamentLevel"], "number": mm["matchNum"],
                  "actual_start": mm.get("actualStartTime"), "post_result": mm.get("postResultTime")},
        "alliance": row["alliance"].lower(), "station": row["station"],
        "teams": [{"team": t["teamNumber"], "alliance": t["alliance"].lower(), "station": t["station"]} for t in mm["teams"]],
        "scores": {"red": scores.get("red"), "blue": scores.get("blue")} if scores else None,
    }


def lookup(team_number: int, label: str, season: Optional[int], rec_start: Optional[datetime], rec_duration: float,
           competition: Optional[str] = None, fetch=None) -> dict:
    """Never raises: returns {"status": "found"|"not_found"|"unavailable", ...}."""
    if not season:
        return {"status": "unavailable", "reason": "This season config has no ftcscout_season, so official results can't be looked up."}
    try:
        team = fetch_team(team_number, season, fetch or _post)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"status": "unavailable", "reason": f"Couldn't reach FTCScout ({getattr(exc, 'reason', exc)}). "
                                                    "Re-run the analysis when the laptop is online."}
    except Exception as exc:
        return {"status": "unavailable", "reason": f"FTCScout lookup failed: {exc}"}
    if not team:
        return {"status": "not_found", "reason": f"FTCScout has no team {team_number}."}
    event, row, how, warnings = choose_match(team, label, rec_start, rec_duration, competition)
    if not row:
        return {"status": "not_found", "reason": warnings[-1], "warnings": warnings[:-1]}
    return summarize(event, row, how, warnings, team_number, season)


def start_from_official(official: dict, rec_start: Optional[datetime], lag_s: float = 1.1) -> Optional[float]:
    """Match start in video seconds from the official start time: the scorekeeper's start button comes
    about `lag_s` before the clock visibly starts (1.03 s and 1.16 s on the two real recordings)."""
    if not official or official.get("status") != "found" or not rec_start:
        return None
    start = _t(official["match"].get("actual_start"))
    return None if start is None else round((start - rec_start).total_seconds() + lag_s, 2)
