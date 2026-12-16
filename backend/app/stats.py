"""Match statistics. Pure functions, no database, so they're easy to test.

Every number here is only as good as the tagging. "Idle" means "nothing was tagged",
not "the robot did nothing" - that becomes measurable once CV tracking exists.
"""
from dataclasses import dataclass
from statistics import mean, median, pstdev
from typing import Optional

from .seasons import Season


@dataclass
class TaggedAction:
    event_type: str
    video_time: float
    confirmed: bool = True
    source: str = "manual"


def _r(x: Optional[float], nd: int = 1) -> Optional[float]:
    return None if x is None else round(x, nd)


def period_of(t: float, season: Season) -> str:
    for p in season.periods:
        if p.start <= t < p.end:
            return p.key
    return "outside_match"


def _block(actions: list[dict], season: Season) -> dict:
    """Stats for one slice of the match (a period, or the whole thing)."""
    types = {e.key: e for e in season.event_types}
    attempts = [a for a in actions if types[a["event_type"]].attempt]
    makes = [a for a in attempts if types[a["event_type"]].success]
    # Cycle time = gap between consecutive scoring attempts (made or missed).
    gaps = [b["match_time"] - a["match_time"] for a, b in zip(attempts, attempts[1:])]
    counts = {e.key: 0 for e in season.event_types}
    for a in actions:
        counts[a["event_type"]] += 1
    points_configured = all(types[k].points is not None for k, n in counts.items() if n)
    points = sum((types[a["event_type"]].points or 0) for a in actions) if points_configured else None
    return {
        "attempts": len(attempts),
        "scored": len(makes),
        "missed": len(attempts) - len(makes),
        "success_rate": _r(len(makes) / len(attempts), 3) if attempts else None,
        "median_cycle_s": _r(median(gaps)) if gaps else None,
        "mean_cycle_s": _r(mean(gaps)) if gaps else None,
        "fastest_cycle_s": _r(min(gaps)) if gaps else None,
        "counts": counts,
        "estimated_points": points,
    }


def idle_gaps(actions: list[dict], season: Season) -> list[dict]:
    """Untagged stretches longer than the threshold, inside each active period."""
    limit = season.inactivity_threshold_s
    gaps = []
    for p in season.periods:
        if not p.active:
            continue
        times = [p.start] + [a["match_time"] for a in actions if a["period"] == p.key] + [p.end]
        for a, b in zip(times, times[1:]):
            if b - a > limit:
                gaps.append({"period": p.key, "start": _r(a), "end": _r(b), "duration": _r(b - a)})
    return gaps


def compute_match_stats(actions: list[TaggedAction], season: Season, start_offset: Optional[float]) -> dict:
    offset = start_offset if start_offset is not None else 0.0
    used = [a for a in actions if a.confirmed and season.event_type(a.event_type)]
    rows = sorted(
        (
            {"event_type": a.event_type, "match_time": a.video_time - offset}
            for a in used
        ),
        key=lambda r: r["match_time"],
    )
    for r in rows:
        r["period"] = period_of(r["match_time"], season)
    in_match = [r for r in rows if r["period"] != "outside_match"]

    by_period = {p.key: _block([r for r in in_match if r["period"] == p.key], season)
                 for p in season.periods if p.active}
    gaps = idle_gaps(in_match, season)
    active_time = sum(p.end - p.start for p in season.periods if p.active)
    idle_total = sum(g["duration"] for g in gaps)

    attempts = [r for r in in_match if season.event_type(r["event_type"]).attempt]
    cycles = [
        {"start": _r(a["match_time"]), "end": _r(b["match_time"]),
         "duration": _r(b["match_time"] - a["match_time"]), "period": b["period"]}
        for a, b in zip(attempts, attempts[1:])
        if a["period"] == b["period"]  # don't count the auto->teleop gap as a cycle
    ]

    warnings = []
    if start_offset is None:
        warnings.append("Match start not set: times are video times, so periods may be wrong.")
    if not season.verified:
        warnings.append(f"Season config '{season.name}' is unverified: check periods against the manual.")
    outside = len(rows) - len(in_match)
    if outside:
        warnings.append(f"{outside} tag(s) fall outside the match window and were ignored.")
    auto_counted = sum(1 for a in used if a.source == "autopilot")
    if auto_counted:
        warnings.append(f"{auto_counted} tag(s) were detected automatically and counted without a person checking.")
    unconfirmed = len(actions) - len(used)
    if unconfirmed:
        warnings.append(f"{unconfirmed} unconfirmed or unknown tag(s) were excluded.")

    return {
        "overall": _block(in_match, season),
        "by_period": by_period,
        "cycles": cycles,
        "idle_gaps": gaps,
        "idle_total_s": _r(idle_total),
        "idle_pct": _r(idle_total / active_time, 3) if active_time else None,
        "tag_count": len(in_match),
        "auto_tag_count": sum(1 for a in used if a.source == "autopilot"),
        "warnings": warnings,
    }


def consistency(values: list[Optional[float]]) -> Optional[dict]:
    """Spread of a metric across matches. Lower std = more consistent."""
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return None
    return {"mean": _r(mean(vals), 2), "std": _r(pstdev(vals), 2),
            "min": _r(min(vals), 2), "max": _r(max(vals), 2), "n": len(vals)}
