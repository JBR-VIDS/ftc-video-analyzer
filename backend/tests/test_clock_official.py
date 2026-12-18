"""Clock reading and official-result matching (using real FTCScout data saved in a fixture)."""
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import clock, official

TEAM = json.loads((Path(__file__).parent / "fixtures" / "ftcscout_team_16311.json").read_text())
Q4_START = datetime(2026, 12, 12, 19, 53, 36, 837000, tzinfo=timezone.utc)  # a Pixel's file name: PXL_20261212_195336837


def fake_clock(start, with_auto=True, noise=True, seed=1, transition=8.9):
    """Readings a camera would see: 2:30 still, auto countdown, 0:08 transition countdown, TeleOp 2:00 -> 0:00."""
    rnd = random.Random(seed)
    out = []
    for i in range(0, 170):
        t = float(i)
        el = t - start
        if el < 0:
            v = 150
        elif el < 30:
            v = 150 - int(el)
        elif el < 30 + transition:
            v = int(30 + transition - el)
        elif el < 30 + transition + 120:
            v = 120 - int(el - 30 - transition)
        else:
            v = 0
        if not with_auto and el < 30 + transition:
            continue
        if noise and rnd.random() < 0.4:  # clock often out of frame or blurred
            continue
        if noise and rnd.random() < 0.05:
            v = rnd.randint(10, 149)  # a misread
        out.append((t, v))
    return out


def test_parse_clock_fixes_common_ocr_mistakes():
    assert clock.parse_clock("2:30") == 150 and clock.parse_clock(" 0:07 ") == 7
    assert clock.parse_clock("O:O7") == 7 and clock.parse_clock("2.30") == 150
    assert clock.parse_clock("BIOBUZZ") is None and clock.parse_clock("2:75") is None


def test_clock_fit_finds_start_through_gaps_and_misreads():
    fit = clock.fit_clock(fake_clock(3.5))
    assert fit and abs(fit["start"] - 3.5) < 1.0 and fit["basis"] == "autonomous clock"
    assert abs(fit["transition_s"] - 8.9) < 1.5 and fit["confidence"] > 0.5


def test_clock_fit_from_teleop_only_when_recording_began_late():
    fit = clock.fit_clock(fake_clock(-20, with_auto=False, transition=8))  # match began 20 s before recording
    assert fit and fit["basis"] == "TeleOp clock" and abs(fit["start"] - (-20)) < 1.5


def test_clock_fit_gives_up_on_too_few_readings():
    assert clock.fit_clock([(1.0, 150), (2.0, 150), (3.0, 149)]) is None


def test_label_parsing():
    assert official.parse_label("Q12") == ("Quals", 0, 12) and official.parse_label("Qualification 4") == ("Quals", 0, 4)
    assert official.parse_label("SF1-2") == ("Semis", 1, 2) and official.parse_label("F2") == ("Finals", 0, 2)
    assert official.parse_label("Practice 3") is None


def run(label, rec_start, comp=None):
    return official.lookup(16311, label, 2026, rec_start, 160, comp, fetch=lambda q, v: {"teamByNumber": TEAM})


def test_official_match_found_by_recording_time_with_real_scores():
    o = run("Q4", Q4_START, "CTX Blackjack Hearts League Meet 2")
    assert o["status"] == "found" and o["how"] == "recording time" and o["match"]["description"] == "Q-4"
    assert o["alliance"] == "red" and o["scores"]["red"]["totalPoints"] == 75 and o["scores"]["blue"]["totalPoints"] == 57
    assert o["scores"]["blue"]["autoHivePoints"] == 20
    assert {t["team"] for t in o["teams"]} == {11503, 16311, 24153, 39209}
    assert abs(official.start_from_official(o, Q4_START) - 1.07) < 0.05  # clock + audio on the real video said 1.0 and 1.29


def test_wrong_typed_label_is_overruled_by_recording_time():
    o = run("Q19", Q4_START)
    assert o["match"]["description"] == "Q-4" and any("Q19" in w for w in o["warnings"])


def test_label_alone_works_without_a_timestamp():
    o = run("Q19", None)
    assert o["status"] == "found" and o["how"] == "match number" and o["scores"]["blue"]["totalPoints"] == 96


def test_not_found_and_offline_are_reported_not_raised():
    assert run("Q7", None)["status"] == "not_found"
    assert run("Q4", Q4_START + timedelta(days=30))["status"] == "not_found"  # label fits, but the date is a month off

    def boom(q, v):
        raise OSError("no network")

    official._cache.clear()
    o = official.lookup(99999, "Q1", 2026, None, 100, None, fetch=boom)
    assert o["status"] == "unavailable" and "online" in o["reason"]
    assert official.lookup(1, "Q1", None, None, 1)["status"] == "unavailable"
