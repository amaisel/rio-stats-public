import pytest

from rio_stats import baselines
from rio_stats.baselines import DEFAULT_RUN_DIST, Baselines, compute_baselines, load, save, win_prob, xba_lookup
from rio_stats.db import connect, write_game
from rio_stats.parse import GameRecord


def mk_game(gid, halves, *, tag=79, innings=9, quitter=None, stadium="Mario Stadium"):
    """halves: list of (inning, half, [(outs, base_state, outcome|None, runs, outs_on_play), ...])"""
    score = {"away": 0, "home": 0}
    events, n = [], 0
    for inning, half, plays in halves:
        bat = "away" if half == 0 else "home"
        for outs, base, outcome, runs, outs_on_play in plays:
            events.append({
                "game_id": gid, "event_num": n, "inning": inning, "half": half,
                "batting_team": bat, "outs": outs, "base_state_before": base,
                "away_score": score["away"], "home_score": score["home"],
                "pa_end": int(outcome is not None), "pa_outcome": outcome,
                "runs_on_play": runs, "outs_on_play": outs_on_play,
            })
            score[bat] += runs
            n += 1
    game = {
        "game_id": gid, "source": "community", "away_score": score["away"],
        "home_score": score["home"], "innings_selected": innings, "innings_played": innings,
        "quitter": quitter, "tag_set_id": tag, "n_events": n, "stadium": stadium,
    }
    return GameRecord(game=game, events=events)


@pytest.fixture
def conn(tmp_path):
    return connect(tmp_path / "c.db")


def test_re24_simple(conn):
    write_game(conn, mk_game(1, [
        (1, 0, [(0, 0, "1B", 0, 0), (0, 1, "HR", 2, 0), (0, 0, "OUT", 0, 3)]),
        (1, 1, [(0, 0, "OUT", 0, 3)]),
    ]))
    b = compute_baselines([conn], tag_set=79, min_n=1)
    assert b.re24["0:0"] == pytest.approx(2 / 3)
    assert b.re24["0:1"] == pytest.approx(2.0)
    assert b.re24_n == {"0:0": 3, "0:1": 1}
    # with a prior (the all-games pool) the thin state leans on its ordering
    prior = Baselines(pool={}, re24={"0:0": 0.5, "0:1": 0.9})
    backed = compute_baselines([conn], tag_set=79, min_n=1, prior=prior)
    assert backed.re24["0:1"] == pytest.approx((2.0 + 100 * 0.9 * (2 / 3) / 0.5) / 101)


def test_re24_skips_incomplete_half_inning(conn):
    write_game(conn, mk_game(2, [
        (1, 0, [(0, 0, "OUT", 0, 3)]),
        (1, 1, [(0, 0, "OUT", 0, 3)]),
        (2, 0, [(0, 0, "1B", 0, 0), (0, 1, "OUT", 0, 1)]),  # quit with 1 out
    ], quitter="away"))
    b = compute_baselines([conn], tag_set=79, min_n=1)
    assert "0:1" not in b.re24
    assert b.re24["0:0"] == 0.0


def test_linear_weight_hr_vs_out(conn):
    write_game(conn, mk_game(3, [
        (1, 0, [(0, 0, "HR", 1, 0), (0, 0, "OUT", 0, 1), (1, 0, "OUT", 0, 1), (2, 0, "OUT", 0, 1)]),
        (1, 1, [(0, 0, "OUT", 0, 1), (1, 0, "OUT", 0, 1), (2, 0, "OUT", 0, 1)]),
    ]))
    b = compute_baselines([conn], tag_set=79, min_n=1)
    assert b.linear_weights["HR"] > b.linear_weights["OUT"]
    assert b.weights.hr > 0


def test_win_prob_backoff(conn):
    b = compute_baselines([conn], tag_set=79)
    kw = dict(innings_selected=9, inning=1, half=0, outs=0, base_state=0)
    assert 0.45 < win_prob(b, diff=0, **kw) < 0.6  # home bats last: a small edge
    assert win_prob(b, diff=6, **kw) > 0.75  # high-scoring game, 9 innings left
    assert win_prob(b, diff=-6, **kw) < 0.25


def test_pool_uses_tag_set_name(conn):
    for gid in range(300):
        write_game(conn, mk_game(1000 + gid, [(1, 0, [(0, 0, "OUT", 0, 3)]), (1, 1, [(0, 0, "OUT", 0, 3)])]))
    b = compute_baselines([conn], tag_set=79, pool_name="Base Game + QoL")
    assert b.pool == {"label": "Base Game + QoL", "games": 300, "tag_set": 79}


def test_pool_fallback(conn):
    for gid in range(5):
        write_game(conn, mk_game(100 + gid, [(1, 0, [(0, 0, "OUT", 0, 3)]), (1, 1, [(0, 0, "OUT", 0, 3)])]))
    b = compute_baselines([conn], tag_set=79)
    assert b.pool == {"label": "all games", "games": 5, "tag_set": None}


def test_save_load_roundtrip(conn, tmp_path):
    write_game(conn, mk_game(1, [(1, 0, [(0, 0, "OUT", 0, 3)]), (1, 1, [(0, 0, "OUT", 0, 3)])]))
    from rio_stats.baselines import BaselineSet
    bs = BaselineSet(pools={"all": compute_baselines([conn], tag_set=79)})
    save(bs, tmp_path / "b.json")
    assert load(tmp_path / "b.json") == bs
    assert load(tmp_path / "missing.json") is None


def test_quit_bottom_half_with_home_ahead_excluded(conn):
    write_game(conn, mk_game(2, [
        (1, 0, [(0, 0, "OUT", 0, 3)]),
        (1, 1, [(0, 0, "1B", 1, 0), (0, 1, "OUT", 0, 1)]),  # away quit mid-inning, home ahead
    ], quitter="away"))
    b = compute_baselines([conn], tag_set=79, min_n=1)
    assert "0:1" not in b.re24


def test_park_factors_and_league_runs(conn):
    low = [(1, 0, [(0, 0, "OUT", 0, 3)]), (1, 1, [(0, 0, "OUT", 0, 3)])]
    high = [(1, 0, [(0, 0, "HR", 2, 0), (0, 0, "OUT", 0, 3)]), (1, 1, [(0, 0, "OUT", 0, 3)])]
    for i in range(40):
        write_game(conn, mk_game(i, low, stadium="Mario Stadium", innings=1))
        write_game(conn, mk_game(100 + i, high, stadium="Wario Palace", innings=1))
    for i in range(5):
        write_game(conn, mk_game(200 + i, high, stadium="Toy Field", innings=1))
    b = compute_baselines([conn], tag_set=79)
    assert b.park_factors["Wario Palace"] > 1 > b.park_factors["Mario Stadium"]
    assert "Toy Field" not in b.park_factors  # too few games: treated as neutral
    assert b.league["R_per_PA"] > 0


def test_runner_on_base_helps_batting_team(conn):
    write_game(conn, mk_game(1, [
        (1, 0, [(0, 0, "1B", 0, 0), (0, 1, "HR", 2, 0), (0, 0, "OUT", 0, 3)]),
        (1, 1, [(0, 0, "OUT", 0, 3)]),
    ]))
    b = compute_baselines([conn], tag_set=79, min_n=1)
    assert b.re24["0:1"] > b.re24["0:0"]
    kw = dict(innings_selected=5, inning=2, outs=0, diff=0)
    # away batting (top): a runner on 1st lowers the home team's chances
    assert win_prob(b, half=0, base_state=1, **kw) < win_prob(b, half=0, base_state=0, **kw)
    # home batting (bottom): it raises them
    assert win_prob(b, half=1, base_state=1, **kw) > win_prob(b, half=1, base_state=0, **kw)


def test_win_prob_is_monotone_in_lead_despite_noisy_cells(conn):
    # Noisy data: home wins when tied, but *loses* when up 1 (small, contrary sample).
    tied_home = [(1, 0, [(0, 0, "OUT", 0, 3)]), (1, 1, [(0, 0, "HR", 1, 0), (0, 0, "OUT", 0, 3)])]
    for i in range(40):
        write_game(conn, mk_game(900 + i, tied_home, innings=2))
    for i in range(8):
        write_game(conn, mk_game(950 + i, [(1, 0, [(0, 0, "OUT", 0, 3)]),
                                           (1, 1, [(0, 0, "HR", 1, 0), (0, 0, "OUT", 0, 3)]),
                                           (2, 0, [(0, 0, "HR", 2, 0), (0, 0, "OUT", 0, 3)]),
                                           (2, 1, [(0, 0, "OUT", 0, 3)])], innings=2))
    b = compute_baselines([conn], tag_set=79)
    kw = dict(innings_selected=2, inning=2, half=0, outs=0, base_state=0)
    probs = [win_prob(b, diff=d, **kw) for d in range(-3, 4)]
    assert probs == sorted(probs)


def _two_inning_baselines(conn):
    for i in range(30):
        write_game(conn, mk_game(1100 + i, [
            (1, 0, [(0, 0, "1B", 0, 0), (0, 1, "OUT", 0, 1), (1, 1, "OUT", 0, 2)]),
            (1, 1, [(0, 0, "HR", 1 if i % 2 else 0, 0), (0, 0, "OUT", 0, 3)]),
            (2, 0, [(0, 0, "OUT", 0, 3)]),
            (2, 1, [(0, 0, "OUT", 0, 3)]),
        ], innings=2))
    return compute_baselines([conn], tag_set=79, min_n=1)


def test_inning_ending_out_never_helps_batting_team(conn):
    b = _two_inning_baselines(conn)
    # home batting, bottom 1, two outs, tied: the third out sends us to the top of the 2nd
    before = win_prob(b, innings_selected=2, inning=1, half=1, outs=2, base_state=0, diff=0)
    after = win_prob(b, innings_selected=2, inning=2, half=0, outs=0, base_state=0, diff=0)
    assert before >= after
    # away batting, top 1, two outs: the third out sends us to the bottom of the 1st
    before = win_prob(b, innings_selected=2, inning=1, half=0, outs=2, base_state=0, diff=0)
    after = win_prob(b, innings_selected=2, inning=1, half=1, outs=0, base_state=0, diff=0)
    assert before <= after


def test_home_lead_entering_last_bottom_half_is_final(conn):
    b = _two_inning_baselines(conn)
    assert win_prob(b, innings_selected=2, inning=2, half=1, outs=0, base_state=0, diff=1) == 1.0


def test_load_ignores_unknown_keys(tmp_path):
    import json
    p = tmp_path / "b.json"
    p.write_text(json.dumps({"pool": {"label": "x", "games": 0, "tag_set": None}, "we": {"old": [1, 2]},
                             "weights": {"bb": 0.7, "hbp": 0.7, "single": 0.9, "double": 1.2, "triple": 1.6, "hr": 2.0}}))
    assert load(p).main.pool["label"] == "x"


def _fill(conn, start, n, tag, *, source="community"):
    for i in range(n):
        rec = mk_game(start + i, [(1, 0, [(0, 0, "OUT", 0, 3)]), (1, 1, [(0, 0, "OUT", 0, 3)])], tag=tag)
        rec.game["source"] = source
        write_game(conn, rec)


def test_pool_threshold_counts_community_games_only(conn):
    _fill(conn, 0, 299, 79)
    _fill(conn, 1000, 5, 79, source="local")
    b = compute_baselines([conn], tag_set=79)
    assert b.pool["tag_set"] is None  # 299 community games is not enough


def test_pool_counts_no_mode_games_as_base_game(conn):
    _fill(conn, 0, 300, 79)
    _fill(conn, 1000, 4, -1, source="local")
    b = compute_baselines([conn], tag_set=79)
    assert b.pool == {"label": "tag set 79", "games": 304, "tag_set": 79}


def test_baseline_set_per_tag_set_with_fallback(conn, tmp_path):
    from rio_stats.baselines import compute_baseline_set
    _fill(conn, 0, 300, 79)
    _fill(conn, 1000, 40, 223)
    local = connect(tmp_path / "local.db")
    _fill(local, 5000, 3, -1, source="local")
    _fill(local, 6000, 2, 223, source="local")
    _fill(local, 7000, 1, 79, source="local")
    bs = compute_baseline_set([conn, local], local_tag_sets=[79, 223], names={79: "Base Game + QoL"})
    assert set(bs.pools) == {"79", "all"}
    assert bs.default == "79"
    assert bs.tag_sets == {"79": "79", "223": "all"}
    assert bs.main.pool["label"] == "Base Game + QoL"
    assert bs.for_tag_set(-1) is bs.pools["79"]
    assert bs.for_tag_set(223) is bs.pools["all"]
    assert bs.for_tag_set(999) is bs.pools["all"]  # rule set never seen: compare to everything
    assert bs.pools["all"].pool["games"] == 346


def test_baseline_set_roundtrip_and_old_format(conn, tmp_path):
    import json
    from dataclasses import asdict
    from rio_stats.baselines import BaselineSet, compute_baseline_set
    _fill(conn, 0, 3, 79)
    bs = compute_baseline_set([conn], local_tag_sets=[79])
    save(bs, tmp_path / "b.json")
    assert load(tmp_path / "b.json") == bs
    old = compute_baselines([conn], tag_set=79)
    (tmp_path / "old.json").write_text(json.dumps(asdict(old)))
    loaded = load(tmp_path / "old.json")
    assert isinstance(loaded, BaselineSet) and loaded.main == old and loaded.for_tag_set(223) == old


def test_launch_angle_unwraps_to_degrees():
    from rio_stats.baselines import angle_bin, launch_deg
    assert launch_deg(1024) == pytest.approx(90.0)
    assert launch_deg(4000) == pytest.approx(-8.4375)
    meta = {"angle_min": -10.0, "angle_max": 70.0, "angle_bins": 8, "angle_unit": "deg"}
    assert angle_bin(meta, 4000) == 0 and angle_bin(meta, 0) == 1 and angle_bin(meta, 1024) == 7


def test_xba_cells_leave_bunts_out(conn):
    """A bunt is contact with no swing; a bunt single would otherwise count as a hit in its cell."""
    rec = mk_game(12, [(1, 0, [(0, 0, "1B", 0, 0), (0, 0, "OUT", 0, 1), (1, 0, "1B", 0, 0), (1, 0, "1B", 0, 0),
                               (1, 0, "OUT", 0, 1), (2, 0, "OUT", 0, 1)]),
                       (1, 1, [(0, 0, "OUT", 0, 3)])])
    # (contact row's swing, event's swing): two real swings; bunt singles flagged on the contact row
    # (community) and on the event (local); an out with no swing known; a bunt coded "Bunt"
    swings = [("Charge", None), ("Charge", None), ("None", None), (None, "None"), (None, None), ("Bunt", None)]
    rec.contacts = []
    for n, (contact_swing, event_swing) in enumerate(swings):
        rec.events[n]["swing"] = event_swing
        rec.contacts.append({"game_id": 12, "event_num": n, "contact_type": "Perfect", "ball_power": 125.0,
                             "vert_angle": 100.0, "swing_type": contact_swing})
    write_game(conn, rec)
    b = compute_baselines([conn], tag_set=79, min_n=1)
    cell = xba_lookup(b, "Perfect", 125, 100)
    assert (cell["n"], cell["h_rate"]) == (3, pytest.approx(1 / 3))  # the swings and the unknown, not the bunts


def test_old_angle_meta_is_ignored():
    from rio_stats.baselines import Baselines, xba_lookup
    b = Baselines(pool={}, xba={"Perfect:120:0": {"n": 1, "h_rate": 1.0, "tb_rate": 1.0}},
                  xba_meta={"angle_min": 54.0, "angle_max": 4082.0, "power_bin": 20, "angle_bins": 8})
    assert xba_lookup(b, "Perfect", 125, 100) is None  # raw-unit bins from an older file


def test_xba_cells_keep_every_hit_type():
    from collections import Counter

    from rio_stats.baselines import _xba_cell
    c = _xba_cell(Counter({"n": 10, "1B": 3, "2B": 1, "HR": 1, "OUT": 5}))
    assert c == {"n": 10, "h_rate": 0.5, "tb_rate": 0.9, "single_rate": 0.3, "double_rate": 0.1,
                 "triple_rate": 0.0, "hr_rate": 0.1}


def test_calibrate_moves_scoring_to_your_games_with_the_pools_shape():
    from rio_stats.baselines import SCORING_PRIOR_HALVES, Baselines, _mean, calibrate
    pool = [0.6, 0.2, 0.1, 0.05, 0.03, 0.01, 0.01]
    b = Baselines(pool={"label": "p", "games": 500}, run_dist={"0:0": pool, "2:7": [0.5, 0.2, 0.2, 0.1, 0, 0, 0]})
    m0 = _mean(pool)
    cal = calibrate(b, runs=1.0, halves=150)
    target = (150 * 1.0 + SCORING_PRIOR_HALVES * m0) / (150 + SCORING_PRIOR_HALVES)
    assert _mean(cal.run_dist["0:0"]) == pytest.approx(target, abs=1e-6)
    assert cal.pool["scoring"] == {"pool": m0, "yours": 1.0, "halves": 150, "used": pytest.approx(target)}
    # every state moves the same way, and scoring more makes a lead less safe
    assert _mean(cal.run_dist["2:7"]) > _mean(b.run_dist["2:7"])
    kw = dict(innings_selected=5, inning=5, half=0, outs=0, base_state=0, diff=2)
    assert win_prob(cal, **kw) < win_prob(b, **kw)
    # nothing to go on: unchanged; few games: mostly the pool
    assert calibrate(b, None, 0) is b
    assert _mean(calibrate(b, 1.0, 5).run_dist["0:0"]) < m0 + 0.1 * (1.0 - m0)


def test_scoring_counts_runs_from_the_start_of_innings(conn):
    from rio_stats.baselines import scoring
    rec = mk_game(1, [
        (1, 0, [(0, 0, "HR", 1, 0), (0, 0, "1B", 0, 0), (0, 1, "HR", 2, 0), (0, 0, "OUT", 0, 3)]),
        (1, 1, [(0, 0, "OUT", 0, 3)]),
    ])
    runs, halves = scoring([(rec.game, rec.events)])
    # every PA that starts with no outs and nobody on: the leadoff man (3 runs still to
    # come), after each homer (2, then 0), and the bottom of the 1st (0)
    assert (runs, halves) == (pytest.approx((3 + 2 + 0 + 0) / 4), 2)


def test_fip_weights_come_from_run_values():
    from rio_stats.baselines import Baselines, fip_weights
    from rio_stats.stats import FIP_WEIGHTS
    lw = {"HR": 1.4, "BB": 0.3, "K": -0.3, "1B": 0.45, "2B": 0.75, "3B": 1.0, "OUT": -0.25}
    bat = {"AB": 100, "H": 30, "K": 20, "SF": 0, "1B": 20, "2B": 6, "3B": 1, "HR": 3}
    b = Baselines(pool={}, linear_weights=lw, league={"batting": bat})
    bip = (20 * 0.45 + 6 * 0.75 + 1 * 1.0 + 50 * -0.25) / 77
    assert fip_weights(b) == tuple(round(9 * (lw[k] - bip), 2) for k in ("HR", "BB", "K"))
    assert fip_weights(None) == FIP_WEIGHTS == fip_weights(Baselines(pool={}))


@pytest.mark.parametrize("dist", [DEFAULT_RUN_DIST, [0.3, 0.3, 0.2, 0.1, 0.05, 0.03, 0.02]])
def test_extra_innings_play_like_the_last_one(dist):
    """Both teams score from one distribution, so a tie entering extras is a coin flip,
    which is also what a game called a draw is worth: capped or not, extras need no
    rule of their own, and an extra inning is valued exactly like the last one."""
    b = Baselines(pool={}, run_dist={"0:0": dist})
    assert baselines._markov(b).extra_tie == pytest.approx(0.5)
    for half, outs, bases, diff in [(0, 0, 0, 0), (0, 1, 3, -1), (1, 0, 0, 0), (1, 2, 4, -1), (1, 0, 1, -2)]:
        last = win_prob(b, innings_selected=5, inning=5, half=half, outs=outs, base_state=bases, diff=diff)
        for inning in (6, 8):
            assert win_prob(b, innings_selected=5, inning=inning, half=half, outs=outs, base_state=bases,
                            diff=diff) == pytest.approx(last)
    # tied after regulation: the top of the 6th starts at a coin flip
    assert win_prob(b, innings_selected=5, inning=6, half=0, outs=0, base_state=0, diff=0) == pytest.approx(0.5)
    # the home team bats last: tied in the bottom of an extra is better than even
    assert win_prob(b, innings_selected=5, inning=7, half=1, outs=0, base_state=0, diff=0) > 0.5


# --- fielding: arm / double-play tables and community totals --------------------------

GROUNDER = {"contact_type": "Nice - Left", "ball_power": 100.0, "vert_angle": 4000.0, "max_height": 0.5,
            "swing_type": "Slap", "landing_x": -5.0, "landing_z": 30.0, "hang_time": 20.0}
LINER = {"contact_type": "Perfect", "ball_power": 140.0, "vert_angle": 100.0, "max_height": 4.0,
         "swing_type": "Slap", "landing_x": 25.0, "landing_z": 50.0, "hang_time": 80.0}


def _fielding_game(gid, *, fielder="Yoshi", outfielder="DK", source="community"):
    """A single to RF taking the runner from 1st to 3rd, then a 6-4-3 double play."""
    rec = mk_game(gid, [(1, 0, [(0, 1, "1B", 0, 0), (0, 5, "OUT", 0, 2), (2, 4, "OUT", 0, 1)]),
                        (1, 1, [(0, 0, "OUT", 0, 3)])])
    rec.game["source"] = source
    rec.contacts = [{"game_id": gid, "event_num": 0, **LINER, "fielder_char": outfielder, "fielder_pos": "RF"},
                    {"game_id": gid, "event_num": 1, **GROUNDER, "fielder_char": fielder, "fielder_pos": "SS"}]
    rec.runners = [{"game_id": gid, "event_num": 0, "slot": "1B", "char": "Mario", "initial_base": 1, "result_base": 3},
                   {"game_id": gid, "event_num": 1, "slot": "1B", "char": "Luigi", "initial_base": 1,
                    "result_base": 255, "out_type": "Force"}]
    rec.char_positions = [{"game_id": gid, "team": "home", "roster_loc": 0, "char": fielder, "position": "SS",
                           "batters": 4}]
    return rec


def test_arm_dp_tables_counted(conn):
    write_game(conn, _fielding_game(1))
    b = compute_baselines([conn], tag_set=79, min_n=1)
    assert b.arm["1:1B:RF:0"] == [1, 0, 0, 1, 0, 0]
    assert b.arm["1:1B:RF:0:5"] == [1, 0, 0, 1, 0, 0]  # 56 m out
    assert b.dp["SS:0:5"] == [1, 1]


def test_fielding_totals_community_only(conn):
    write_game(conn, _fielding_game(1))
    write_game(conn, _fielding_game(2, fielder="Wario", outfielder="Boo", source="local"))
    b = compute_baselines([conn], tag_set=79, min_n=1)
    assert set(b.fielding) == {"Yoshi", "DK"}
    assert b.fielding["Yoshi"]["SS"]["batters"] == 4 and b.fielding["Yoshi"]["SS"]["balls"] == 1
    assert b.dp["SS:0:5"] == [2, 2]  # expectations use the whole pool


def test_tables_skip_null_fielder(conn):
    rec = _fielding_game(1)
    for c in rec.contacts:
        c["fielder_char"] = None
    write_game(conn, rec)
    b = compute_baselines([conn], tag_set=79, min_n=1)
    assert b.arm == {} and b.dp == {} and b.fielding == {"Yoshi": {"SS": b.fielding["Yoshi"]["SS"]}}
    assert b.fielding["Yoshi"]["SS"]["balls"] == 0  # played SS, fielded nothing


def test_save_load_keeps_fielding(conn, tmp_path):
    write_game(conn, _fielding_game(1))
    from rio_stats.baselines import BaselineSet
    bs = BaselineSet(pools={"all": compute_baselines([conn], tag_set=79, min_n=1)})
    assert bs.main.fielding and bs.main.arm and bs.main.dp
    save(bs, tmp_path / "b.json")
    assert load(tmp_path / "b.json") == bs


def test_fielding_centered_by_position(conn):
    write_game(conn, _fielding_game(1))
    write_game(conn, _fielding_game(2, fielder="Wario", outfielder="Boo"))
    b = compute_baselines([conn], tag_set=79, min_n=1)
    assert set(b.field_center) == {"SS", "RF"}
    for pos in ("SS", "RF"):
        tot = sum(d[pos]["range_runs"] + d[pos]["arm_runs"] + d[pos]["dp_runs"] for d in b.fielding.values() if pos in d)
        assert abs(tot) < 1e-9  # the community's average fielder at a position is 0
