"""The Recoil (team 16311) tab: everything we know about one team's BIOBUZZ season, compiled in one place.

Official data (every played match, from FTCScout) is the backbone; our own video analysis is attached to the matches that
have a recording. Matches without a video still show their official numbers, so the table is complete either way."""
import csv
import io
import json
from collections import defaultdict
from statistics import mean, pstdev
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlmodel import Session

from . import metrics
from .db import get_session
from .models import Match

TEAM = 16311
router = APIRouter(prefix="/api", tags=["recoil"])

BREAKDOWN = [("auto_points", "Autonomous"), ("teleop_points", "TeleOp"), ("park_endgame", "Endgame park"),
             ("auto_leave", "Auto leave"), ("auto_park", "Auto park"), ("teleop_hive", "TeleOp hive"),
             ("teleop_flower", "TeleOp flower"), ("teleop_garden", "TeleOp garden"), ("tips", "Tips (count)")]


def _stat(vals: list[float]) -> Optional[dict]:
    if not vals:
        return None
    return {"n": len(vals), "avg": round(mean(vals), 1), "best": max(vals), "worst": min(vals),
            "spread": round(pstdev(vals), 1) if len(vals) > 1 else 0.0}


def _video_detail(m: Match) -> dict:
    """What our analysis found in one recording, boiled down for a table."""
    res = json.loads(m.analysis_json) if m.analysis_json else {}
    sc = res.get("scores") or {}
    timing = res.get("timing") or {}
    out = {"match_id": m.id, "status": m.analysis_status, "start_s": timing.get("start"),
           "start_method": timing.get("method"), "start_confidence": timing.get("confidence"),
           "warnings": res.get("warnings") or [], "camera_moving_pct": ((res.get("activity") or {}).get("camera") or {}).get("moving_pct")}
    if sc.get("source") == "scorebar":
        a = sc["alliance_scores"]
        out["live"] = {"red": a["red"]["final"], "blue": a["blue"]["final"],
                       "red_auto": a["red"].get("at_auto_end"), "blue_auto": a["blue"].get("at_auto_end"),
                       "vs_official": sc.get("vs_official")}
    return out


def compile_team(session: Session, team: int = TEAM, fetch=None) -> dict:
    ov = metrics.overview(session, team, fetch)
    rows = [r for r in ov["rows"] if "score" in r["metrics"]]
    n = len(rows)
    wins = sum(1 for r in rows if r["metrics"]["win"] == 1.0)
    ties = sum(1 for r in rows if r["metrics"]["win"] == 0.5)

    def series(key):
        return [r["metrics"][key] for r in rows if key in r["metrics"]]

    summary = {"matches": n, "wins": wins, "losses": n - wins - ties, "ties": ties,
               "win_rate": round(wins / n, 3) if n else None,
               "score": _stat(series("score")), "auto": _stat(series("auto_points")), "teleop": _stat(series("teleop_points")),
               "margin": _stat(series("margin"))}
    breakdown = []
    for key, label in BREAKDOWN:
        s = _stat(series(key))
        if s:
            breakdown.append({"key": key, "label": label, **s})

    partners: dict = defaultdict(list)
    opps: dict = defaultdict(list)
    for r in rows:
        for t in r["partners"]:
            partners[t].append(r)
        for t in r["opponents"]:
            opps[t].append(r)

    def table(d):
        return sorted(({"team": t, "matches": len(rs), "avg_score": round(mean(x["metrics"]["score"] for x in rs), 1),
                        "wins": sum(1 for x in rs if x["metrics"]["win"] == 1.0)} for t, rs in d.items()),
                      key=lambda x: (-x["matches"], -x["avg_score"]))

    ids = [r["match_id"] for r in ov["rows"] if r.get("match_id")]
    videos = {}
    for mid in ids:
        m = session.get(Match, mid)
        if m:
            videos[mid] = _video_detail(m)
    out_rows = [{**{k: r[k] for k in ("key", "event", "event_code", "match", "started", "alliance", "partners", "opponents", "metrics",
                                      "match_id", "analyzed")},
                 "video": videos.get(r.get("match_id"))} for r in ov["rows"]]
    return {"team": team, "name": ov.get("team_name") or "Recoil", "season": ov["season"], "offline": ov["offline"],
            "summary": summary, "breakdown": breakdown, "events": ov["events"], "growth": ov["growth"],
            "season_rank": ov["season_rank"], "rows": out_rows, "partners": table(partners), "opponents": table(opps),
            "coverage": {"played": n, "with_video": sum(1 for r in out_rows if r["match_id"]),
                         "analyzed": sum(1 for r in out_rows if r["analyzed"]),
                         "missing_video": [f"{r['event_code']} {r['match']}" for r in out_rows if not r["match_id"]]},
            "metrics": ov["metrics"]}


@router.get("/recoil")
def recoil(session: Session = Depends(get_session)):
    return compile_team(session)


@router.get("/recoil.csv")
def recoil_csv(session: Session = Depends(get_session)):
    data = compile_team(session)
    keys = [k for k, *_ in [(m["key"],) for m in data["metrics"]] if any(k in r["metrics"] for r in data["rows"])]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["event", "match", "started", "alliance", "partners", "opponents", "has_video", "video_start_s", "live_red", "live_blue"] + keys)
    for r in data["rows"]:
        v = r.get("video") or {}
        live = v.get("live") or {}
        w.writerow([r["event"], r["match"], r["started"], r["alliance"], " ".join(map(str, r["partners"])),
                    " ".join(map(str, r["opponents"])), bool(r["match_id"]), v.get("start_s"), live.get("red"), live.get("blue")]
                   + [r["metrics"].get(k, "") for k in keys])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="recoil-16311-biobuzz.csv"'})
