from app import scorebar


def test_misreads_cannot_move_the_staircase():
    # one stray "603" and a dip must be ignored; two agreeing readings confirm a rise
    samples = [(1, 0), (2, 0), (3, 16), (4, 603), (5, 16), (6, 16), (7, 4), (8, 36), (9, 36), (10, 36)]
    tl = scorebar.clean_timeline([(t, v if v < 400 else None) for t, v in samples])
    assert [v for _, v in tl] == [0, 16, 36]


def test_summary_shifts_to_match_time_and_reads_auto_end():
    bar = [{"t": 10 + i, "red": r, "blue": b, "red_teams": [11503], "blue_teams": []}
           for i, (r, b) in enumerate([(0, 0), (0, 0), (16, 0), (16, 0), (16, 26), (16, 26), (40, 26), (40, 26)])]
    s = scorebar.summarize(bar, start=10.0, auto_end=3.5)
    assert s["red"]["last"] == 40 and s["blue"]["last"] == 26
    assert s["red"]["at_auto_end"] == 16
    assert scorebar.summarize([{"t": 50, "red": 9, "blue": None}, {"t": 51, "red": 9, "blue": None}], 0.0)["red"]["at_auto_end"] is None
    assert s["red"]["events"][0]["points"] == 16
    assert s["red_teams"] == [11503]


def test_live_view_reports_what_the_reader_just_saw():
    from app import autopilot
    p = autopilot._Progress(987654)
    p.sample({"t": 12.0, "progress": 0.25, "clock": 138, "bar": {"red": 36, "blue": 26}})
    live = autopilot.LIVE[987654]
    assert live["clock"] == 138 and live["red"] == 36 and live["blue"] == 26 and live["progress"] == 0.25


def test_impossible_jump_is_ignored():
    tl = scorebar.clean_timeline([(1, 93), (2, 93), (3, 193), (4, 193), (5, 193), (6, 113), (7, 113)])
    assert [v for _, v in tl] == [93, 113]
