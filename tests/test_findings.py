from rio_stats import findings


def _char(name, pa, hr, wrc, avg=0.3, slg=0.5):
    return {"char": name, "batting": {"PA": pa, "HR": hr, "AVG": avg, "SLG": slg, "wRC_plus": wrc},
            "regressed": {"wRC_plus": wrc}}


def test_batting_notes_skip_thin_samples():
    chars = [_char("Petey", 100, 14, 150), _char("Baby Mario", 2, 0, 400), _char("Wario", 30, 0, 40),
             _char("DK", 90, 20, 140)]
    notes = {n["key"]: n for n in findings.batting_notes(chars)}
    assert notes["best_bat"]["caption"] == "wRC+ for Petey, your best bat"
    assert notes["homers"]["stat"] == "20" and "34 homers came from DK" in notes["homers"]["caption"]
    assert notes["weak_bat"]["caption"].startswith("wRC+ for Wario")


def test_batting_notes_negative_wrc_uses_minus_sign():
    chars = [_char("A", 50, 5, 120), _char("B", 50, 0, 110), _char("C", 25, 0, -22)]
    weak = [n for n in findings.batting_notes(chars, "opp") if n["key"] == "weak_bat"][0]
    assert weak["stat"] == "−22"
    assert [n for n in findings.batting_notes(chars, "opp") if n["key"] == "best_bat"][0]["caption"].endswith("the CPU's best bat")


def _pitcher(name, outs, era_m, fip_m, whiff, k=10):
    return {"char": name, "pitching": {"outs": outs, "ERA": era_m / 10, "ERA_minus": era_m, "FIP_minus": fip_m, "K": k},
            "against": {"AVG": 0.4}, "pitches": {"whiff_pct": whiff}}


def test_pitching_notes():
    stats = {"team": {"pitching": {"ERA": 8.0, "ERA_minus": 90}, "lg": {"ERA": 8.9}, "pitches": {"whiff_pct": 0.35}},
             "pitchers": [_pitcher("Boo", 171, 52, 59, 0.37), _pitcher("Luigi", 33, 166, 165, 0.33),
                          _pitcher("Daisy", 38, 96, 93, 0.41), _pitcher("Baby Mario", 1, 1490, 76, 0.9)]}
    notes = {n["key"]: n for n in findings.pitching_notes(stats)}
    assert notes["staff"]["caption"] == "ERA- for your staff, 10% better than average"
    assert notes["best_arm"]["caption"] == "ERA- for Boo, your best arm" and "agrees" in notes["best_arm"]["text"]
    assert notes["weak_arm"]["caption"].startswith("ERA- for Luigi")  # Baby Mario's 0.1 IP doesn't count
    assert notes["whiff"]["caption"] == "of swings miss against Daisy"


def _field(char, pos, balls, runs, hits=0.0, arm=0, arm_runs=0.0):
    return {"char": char, "pos": pos, "balls": balls, "runs": runs, "hits_saved": hits, "regressed": {"per100": runs / 10},
            "arm_chances": arm, "arm_runs": arm_runs, "kills": 0}


def test_fielding_notes():
    rows = [_field("DK", "RF", 120, 9.6, 8.5, arm=30, arm_runs=-2.0), _field("Luigi", "LF", 27, -2.9),
            _field("Bowser Jr", "SS", 40, 1.0), _field("Magikoopa", "LF", 10, 3.0)]
    notes = {n["key"]: n for n in findings.fielding_notes(rows)}
    assert notes["total"]["stat"] == "+10.7"
    assert notes["best_glove"]["caption"] == "runs for DK at RF, your best glove"  # not Magikoopa's 10 balls
    assert notes["weak_glove"]["caption"].startswith("runs for Luigi at LF")
    assert notes["groups"]["caption"].startswith("runs from the outfield")
    assert notes["arm"]["stat"] == "−2.0"
    assert findings.fielding_notes([]) == []
