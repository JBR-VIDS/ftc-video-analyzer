from app.seasons import Period, Season, EventType, load_seasons
from app.stats import TaggedAction, compute_match_stats, consistency


def make_season(points=None):
    return Season(
        key="test", name="Test", verified=True,
        periods=[Period(key="auto", label="Auto", start=0, end=30),
                 Period(key="transition", label="T", start=30, end=38, active=False),
                 Period(key="teleop", label="TeleOp", start=38, end=158)],
        inactivity_threshold_s=8,
        event_types=[
            EventType(key="intake", label="Intake", shortcut="i"),
            EventType(key="score", label="Score", shortcut="s", attempt=True, success=True, points=points),
            EventType(key="miss", label="Miss", shortcut="m", attempt=True, points=0 if points else None),
        ],
    )


def acts(*pairs, offset=0.0):
    return [TaggedAction(t, s + offset) for s, t in pairs]


def test_success_rate_and_cycles_split_by_period():
    season = make_season()
    actions = acts((5, "score"), (12, "miss"), (20, "score"),       # auto
                   (40, "score"), (55, "score"), (70, "miss"))      # teleop
    s = compute_match_stats(actions, season, start_offset=0)
    assert s["by_period"]["auto"]["attempts"] == 3
    assert s["by_period"]["auto"]["scored"] == 2
    assert s["by_period"]["teleop"]["success_rate"] == round(2 / 3, 3)
    assert s["overall"]["success_rate"] == round(4 / 6, 3)
    # teleop cycles: 40->55 (15), 55->70 (15)
    assert s["by_period"]["teleop"]["median_cycle_s"] == 15.0
    # the auto->teleop gap (20 -> 40) must not count as a cycle
    assert all(c["duration"] != 20.0 for c in s["cycles"])
    assert len(s["cycles"]) == 4


def test_start_offset_shifts_video_time_to_match_time():
    season = make_season()
    # Same match, but the video started recording 12.5 s before autonomous.
    s = compute_match_stats(acts((5, "score"), (40, "score"), offset=12.5), season, start_offset=12.5)
    assert s["by_period"]["auto"]["scored"] == 1
    assert s["by_period"]["teleop"]["scored"] == 1
    assert s["warnings"] == []


def test_missing_offset_and_outside_tags_produce_warnings():
    season = make_season()
    s = compute_match_stats(acts((5, "score"), (200, "score")), season, start_offset=None)
    assert any("Match start not set" in w for w in s["warnings"])
    assert any("outside the match window" in w for w in s["warnings"])
    assert s["tag_count"] == 1


def test_idle_gaps_skip_transition_period():
    season = make_season()
    s = compute_match_stats(acts((2, "intake"), (28, "score"), (40, "intake"), (150, "score")),
                            season, start_offset=0)
    periods = [g["period"] for g in s["idle_gaps"]]
    assert "transition" not in periods
    # auto: 2->28 (26 s); teleop: 40->150 (110 s), 150->158 is 8 s which is not > 8
    durations = sorted(g["duration"] for g in s["idle_gaps"])
    assert durations == [26.0, 110.0]


def test_unconfirmed_actions_are_excluded():
    season = make_season()
    actions = [TaggedAction("score", 5), TaggedAction("score", 10, confirmed=False)]
    s = compute_match_stats(actions, season, start_offset=0)
    assert s["overall"]["scored"] == 1
    assert any("unconfirmed" in w for w in s["warnings"])


def test_points_only_when_configured():
    assert compute_match_stats(acts((5, "score")), make_season(), 0)["overall"]["estimated_points"] is None
    s = compute_match_stats(acts((5, "score"), (9, "score"), (14, "miss")), make_season(points=3), 0)
    assert s["overall"]["estimated_points"] == 6


def test_empty_match():
    s = compute_match_stats([], make_season(), 0)
    assert s["overall"]["attempts"] == 0
    assert s["overall"]["success_rate"] is None
    assert s["idle_total_s"] == 150.0  # 30 auto + 120 teleop, all untagged


def test_consistency():
    assert consistency([5, None]) is None
    c = consistency([4, 6])
    assert c["mean"] == 5 and c["std"] == 1


def test_shipped_season_configs_are_valid():
    seasons = load_seasons()
    assert seasons
    for s in seasons.values():
        assert s.match_length > 0
