"""Everything we measure about a match, as flat numbers, and how they change over a season.

Two sources, both automatic:
  * official  - FTCScout: score, auto/TeleOp split, every scoring category, penalties, ranking points, win.
                Available for EVERY match the team played, even ones nobody filmed.
  * video     - from the recording: how busy the field was in each period, quiet time, camera steadiness,
                match-start lag; plus hand-tagged scoring if someone did any.

`overview()` joins them into one chronological table and works out growth: first half of the season
vs second half, and the trend per match. Direction-aware ("penalties going down" is good).
"""
import json
from datetime import datetime, timezone
from statistics import mean, pstdev
from typing import Optional

from sqlmodel import Session, select

from . import official
from .models import Match, Team
from .seasons import default_season_key, get_season

# key -> (label, group, unit, better) ; better: "up" / "down" / None (just informative)
METRICS: dict[str, tuple[str, str, str, Optional[str]]] = {
    "score": ("Alliance score", "Results", "pts", "up"),
    "opp_score": ("Opponent score", "Results", "pts", None),
    "margin": ("Winning margin", "Results", "pts", "up"),
    "win": ("Win rate", "Results", "", "up"),
    "auto_points": ("Autonomous points", "Autonomous", "pts", "up"),
    "auto_leave": ("Auto leave points", "Autonomous", "pts", "up"),
    "auto_park": ("Auto park points", "Autonomous", "pts", "up"),
    "auto_hive": ("Auto hive points", "Autonomous", "pts", "up"),
    "teleop_points": ("TeleOp points", "TeleOp", "pts", "up"),
    "teleop_hive": ("TeleOp hive points", "TeleOp", "pts", "up"),
    "teleop_flower": ("TeleOp flower points", "TeleOp", "pts", "up"),
    "teleop_garden": ("TeleOp garden points", "TeleOp", "pts", "up"),
    "park_endgame": ("Endgame park points", "TeleOp", "pts", "up"),
    "tips": ("Tips", "TeleOp", "", "up"),
    "bonus_rp": ("Bonus ranking points", "Ranking", "", "up"),
    "penalties_given": ("Penalty points we gave away", "Discipline", "pts", "down"),
    "penalties_received": ("Penalty points we received", "Discipline", "pts", None),
    "fouls": ("Fouls committed", "Discipline", "", "down"),
    "activity_auto": ("Field activity, autonomous", "From video", "%", None),
    "activity_teleop": ("Field activity, TeleOp", "From video", "%", None),
    "activity_endgame": ("Field activity, last 30 s", "From video", "%", None),
    "quiet_s": ("Seconds with nothing moving", "From video", "s", "down"),
    "tagged_scored": ("Hand-tagged scores", "From video", "", "up"),
    "tagged_success_rate": ("Hand-tagged success rate", "From video", "%", "up"),
}


def _n(x) -> float:
    return float(x or 0)


def official_metrics(row: dict) -> dict:
    """Metrics from one FTCScout team-match row ({alliance, station, match{...}})."""
    m = row["match"]
    sc = m.get("scores") or {}
    me, opp = row["alliance"].lower(), ("blue" if row["alliance"].lower() == "red" else "red")
    mine, theirs = sc.get(me), sc.get(opp)
    if not mine or not theirs:
        return {}
    out = {
        "score": _n(mine["totalPoints"]), "opp_score": _n(theirs["totalPoints"]),
        "auto_points": _n(mine["autoPoints"]), "teleop_points": _n(mine["dcPoints"]),
        "auto_leave": _n(mine.get("autoLeavePoints")), "auto_park": _n(mine.get("autoParkPoints")),
        "auto_hive": _n(mine.get("autoHivePoints")), "teleop_hive": _n(mine.get("dcHivePoints")),
        "teleop_flower": _n(mine.get("dcFlowerPoints")), "teleop_garden": _n(mine.get("dcGardenPoints")),
        "park_endgame": _n(mine.get("dcParkPoints")), "tips": _n(mine.get("tips")),
        "bonus_rp": _n(mine.get("swarmRp")) + _n(mine.get("pollinator1Rp")) + _n(mine.get("pollinator2Rp")),
        "penalties_given": _n(mine.get("penaltyPointsCommitted")), "penalties_received": _n(mine.get("penaltyPointsByOpp")),
        "fouls": _n(mine.get("minorsCommitted")) + _n(mine.get("majorsCommitted")),
    }
    out["margin"] = out["score"] - out["opp_score"]
    out["win"] = 1.0 if out["margin"] > 0 else (0.5 if out["margin"] == 0 else 0.0)
    return out


def video_metrics(result: dict, season, tag_stats: Optional[dict] = None) -> dict:
    """Metrics from an analysis result (see autopilot.py), and from hand tags if there are any."""
    out: dict = {}
    act = (result or {}).get("activity") or {}
    start = ((result or {}).get("timing") or {}).get("start")
    series, step = act.get("activity"), act.get("step_s")
    if series and step and start is not None:
        def window(a, b):
            vals = [v for i, v in enumerate(series) if a <= i * step - start < b]
            return round(mean(vals) * 100, 2) if vals else None

        periods = {p.key: p for p in season.periods}
        if "auto" in periods:
            out["activity_auto"] = window(periods["auto"].start, periods["auto"].end)
        if "teleop" in periods:
            out["activity_teleop"] = window(periods["teleop"].start, periods["teleop"].end)
        out["activity_endgame"] = window(season.match_length - 30, season.match_length)
        if act.get("quiet_total_s") is not None:
            out["quiet_s"] = act["quiet_total_s"]
    if tag_stats and tag_stats.get("tag_count"):
        out["tagged_scored"] = tag_stats["overall"]["scored"]
        if tag_stats["overall"]["success_rate"] is not None:
            out["tagged_success_rate"] = round(tag_stats["overall"]["success_rate"] * 100, 1)
    return {k: v for k, v in out.items() if v is not None}


def info_metrics(result: dict) -> dict:
    """Facts about the recording itself (kept for reference, not trended)."""
    cam = ((result or {}).get("activity") or {}).get("camera") or {}
    return {k: v for k, v in {
        "camera_moving_pct": cam.get("moving_pct"),
        "match_start_s": ((result or {}).get("timing") or {}).get("start"),
        "start_methods_agreeing": ((result or {}).get("timing") or {}).get("agreeing_methods"),
        "video_seconds": ((result or {}).get("video") or {}).get("duration"),
    }.items() if v is not None}


# ---------- season overview ----------

def _slope(ys: list[float]) -> float:
    n = len(ys)
    xm, ym = (n - 1) / 2, mean(ys)
    den = sum((x - xm) ** 2 for x in range(n))
    return sum((x - xm) * (y - ym) for x, y in enumerate(ys)) / den if den else 0.0


def growth(rows: list[dict]) -> dict:
    """Per metric: first-half average vs second-half average and the trend per match.
    Needs at least 4 matches with the metric. `verdict` accounts for which direction is good, and calls
    it 'steady' unless the change is bigger than half the match-to-match spread (so noise isn't a trend)."""
    out = {}
    for key, (label, group, unit, better) in METRICS.items():
        ys = [r["metrics"][key] for r in rows if key in r["metrics"]]
        if len(ys) < 4:
            continue
        half = len(ys) // 2
        early, late = mean(ys[:half]), mean(ys[-half:])
        spread = pstdev(ys)
        delta = late - early
        if better is None or abs(delta) <= 0.5 * spread or spread == 0:
            verdict = "steady" if better else "info"
        else:
            verdict = "improving" if (delta > 0) == (better == "up") else "declining"
        out[key] = {"label": label, "unit": unit, "n": len(ys), "early": round(early, 2), "late": round(late, 2),
                    "delta": round(delta, 2), "slope_per_match": round(_slope(ys), 3), "verdict": verdict,
                    "best": round(max(ys) if better != "down" else min(ys), 2), "average": round(mean(ys), 2)}
    return out


def _when(r: dict) -> str:
    return r.get("started") or r.get("recorded") or ""


def overview(session: Session, team_number: int, fetch=None) -> dict:
    season = get_season(default_season_key())
    year = season.ftcscout_season
    local = list(session.exec(select(Match).join(Team).where(Team.number == team_number)))
    by_official = {(m.event_code, m.official_desc): m for m in local if m.event_code and m.official_desc}

    team, offline_reason = None, None
    if year:
        try:
            team = official.fetch_team(team_number, year, fetch)
        except Exception as exc:  # offline or API change: fall back to what we stored
            offline_reason = str(exc)
    rows, event_stats, event_names = [], {}, {}
    used = set()
    for ev in (team or {}).get("events", []):
        event_names[ev["eventCode"]] = ev["event"]
        if ev.get("stats"):
            event_stats[ev["eventCode"]] = ev["stats"]
        for r in ev.get("matches", []):
            mm = r["match"]
            if not mm.get("hasBeenPlayed", True):
                continue
            metrics = official_metrics(r)
            if not metrics:
                continue
            loc = by_official.get((ev["eventCode"], mm["description"]))
            video = {}
            if loc:
                used.add(loc.id)
                video = {k: v for k, v in json.loads(loc.metrics_json or "{}").items() if k in METRICS}
            mine = r["alliance"].lower()
            rows.append({
                "key": f"{ev['eventCode']}:{mm['description']}", "event_code": ev["eventCode"], "event": ev["event"]["name"],
                "match": mm["description"].replace("-", ""), "started": mm.get("actualStartTime"), "alliance": mine,
                "partners": [t["teamNumber"] for t in mm["teams"] if t["alliance"].lower() == mine and t["teamNumber"] != team_number],
                "opponents": [t["teamNumber"] for t in mm["teams"] if t["alliance"].lower() != mine],
                "metrics": {**metrics, **video}, "match_id": loc.id if loc else None,
                "analyzed": bool(loc and loc.analysis_status == "done"),
            })
    for m in local:  # recordings we couldn't tie to an official match (offline, or not on FTCScout)
        if m.id in used:
            continue
        stored = json.loads(m.metrics_json or "{}")
        rows.append({
            "key": f"local:{m.id}", "event_code": m.event_code, "event": None, "match": m.match_label,
            "started": m.played_at.replace(tzinfo=timezone.utc).isoformat() if m.played_at else None,
            "recorded": (m.recorded_at or m.created_at).isoformat() if (m.recorded_at or m.created_at) else None,
            "alliance": m.alliance, "partners": [], "opponents": [],
            "metrics": {k: v for k, v in stored.items() if k in METRICS}, "match_id": m.id,
            "analyzed": m.analysis_status == "done", "local_only": True,
        })
    rows.sort(key=_when)

    events = []
    for code, rs in _group(rows):
        ev_rows = [r for r in rs if "score" in r["metrics"]]
        st = event_stats.get(code) or {}
        events.append({
            "code": code, "name": (event_names.get(code) or {}).get("name") or (rs[0]["event"] if rs else code),
            "start": (event_names.get(code) or {}).get("start"), "matches": len(rs), "recorded": sum(1 for r in rs if r["match_id"]),
            "wins": sum(1 for r in ev_rows if r["metrics"]["win"] == 1.0), "losses": sum(1 for r in ev_rows if r["metrics"]["win"] == 0.0),
            "avg_score": _avg(ev_rows, "score"), "avg_auto": _avg(ev_rows, "auto_points"), "avg_teleop": _avg(ev_rows, "teleop_points"),
            "rank": st.get("rank"), "rp": st.get("rp"), "opr": (st.get("opr") or {}).get("totalPoints"),
            "opr_auto": (st.get("opr") or {}).get("autoPoints"), "opr_teleop": (st.get("opr") or {}).get("dcPoints"),
        })
    events.sort(key=lambda e: e["start"] or "")
    return {
        "team": team_number, "team_name": (team or {}).get("name"), "season": season.name,
        "offline": offline_reason, "rows": rows, "events": events, "growth": growth(rows),
        "season_rank": (team or {}).get("quickStats"),
        "metrics": [{"key": k, "label": v[0], "group": v[1], "unit": v[2], "better": v[3]} for k, v in METRICS.items()],
        "counts": {"matches": len(rows), "recorded": sum(1 for r in rows if r["match_id"]),
                   "analyzed": sum(1 for r in rows if r["analyzed"])},
    }


def _group(rows):
    seen: dict = {}
    for r in rows:
        seen.setdefault(r["event_code"] or "?", []).append(r)
    return seen.items()


def _avg(rows, key):
    vals = [r["metrics"][key] for r in rows if key in r["metrics"]]
    return round(mean(vals), 1) if vals else None
