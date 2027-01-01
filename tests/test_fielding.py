from rio_stats.baselines import DEFAULT_XBA_META, Baselines, xba_key
from rio_stats.fielding import (
    OUT_END, ball_credit, credits, dp_credit, empty_tally, end_probs, error_kind, in_park, misplay, rate, re,
    swap_value, tally,
)
from rio_stats.stats import Weights

CELL = {"n": 50, "h_rate": 0.5, "tb_rate": 0.7, "single_rate": 0.3, "double_rate": 0.1,
        "triple_rate": 0.0, "hr_rate": 0.1}
W = Weights(0.7, 0.72, 0.9, 1.25, 1.6, 2.0)


def test_in_park_drops_hr():
    p = in_park(CELL)
    assert abs(sum(p.values()) - 1) < 1e-9 and abs(p["1B"] - 0.3 / 0.9) < 1e-9


def test_ball_credit_out_saves():
    hs, runs = ball_credit(CELL, "OUT", W)
    assert abs(hs - 0.4 / 0.9) < 1e-9 and runs > 0


def test_ball_credit_hit_costs():
    hs, runs = ball_credit(CELL, "2B", W)
    assert hs < 0 and runs < 0


def test_ball_credit_roe_is_single():
    assert ball_credit(CELL, "ROE", W) == ball_credit(CELL, "1B", W)


def test_ball_credit_itp_hr_is_triple():
    assert ball_credit(CELL, "HR", W) == ball_credit(CELL, "3B", W)


def test_re_three_outs_is_zero():
    assert re({"2:7": 1.5}, 3, 7) == 0.0


def test_swap_value_kill_vs_held():
    re24 = {"1:1": 0.5, "1:3": 0.9, "2:1": 0.2}
    # single, runner from 1B thrown out at 3B: after state 2 outs, batter on 1B
    killed = swap_value(re24, 2, 1, 0, actual=OUT_END, alt=OUT_END)
    held = swap_value(re24, 2, 1, 0, actual=OUT_END, alt=2)  # would be 1 out, 1B+2B
    assert killed == 0.2 and held == 0.9


def test_swap_value_scored():
    assert swap_value({"0:1": 0.8, "0:5": 1.4}, 0, 1, 1, actual=4, alt=3) == 1.4


def test_end_probs_blends_fine_toward_coarse():
    table = {"c": [100, 0, 50, 50, 0, 0], "c:f": [20, 0, 20, 0, 0, 0]}
    p = end_probs(table, ("c", "c:f"))
    w = 20 / 30
    assert abs(p[2] - (w * 1.0 + (1 - w) * 0.5)) < 1e-9 and abs(sum(p.values()) - 1) < 1e-9


def test_end_probs_thin_is_none():
    assert end_probs({"c": [5, 0, 5, 0, 0, 0]}, ("c", None)) is None


def test_dp_credit_signs():
    re24 = {"1:0": 0.25, "1:1": 0.5, "2:0": 0.1}
    assert dp_credit(re24, 0.4, True, 0, 1) > 0 > dp_credit(re24, 0.4, False, 0, 1)


def test_rate_zero_batters():
    t = {**empty_tally(), "balls": 3, "range_runs": 0.5}
    assert rate(t, None)["per100"] is None


def test_rate_shrinks_toward_prior():
    t = {**empty_tally(), "batters": 300, "range_runs": 6.0}
    r = rate(t, {"per100": 0.0, "range_per100": 0.0, "arm_per_chance": 0.0, "dp_per100": 0.0, "errors_per100": None})
    assert abs(r["per100"] - 2.0) < 1e-9
    assert abs(r["regressed"]["per100"] - 1.0) < 1e-9  # half weight at k = 300


def test_rate_errors_toward_prior():
    t = {**empty_tally(), "batters": 100, "balls": 200, "errors": 4}
    r = rate(t, {"range_per100": 0, "arm_per_chance": 0, "dp_per100": 0, "errors_per100": 1.0})
    assert r["errors_per100"] == 2.0 and abs(r["regressed"]["errors_per100"] - 1.5) < 1e-9


def test_misplay_and_errors():
    assert misplay({"fielder_bobble": "Fumble"}) == "Fumble" and misplay({"fielder_bobble": "None"}) is None
    assert error_kind("Error - Chem") == "chem" and error_kind("Single") is None


# --- one hand-built half-inning through credits() ---------------------------------

GROUND = {"contact_type": "Nice - Left", "ball_power": 100.0, "vert_angle": 4000.0, "max_height": 0.5,
          "swing_type": "Slap", "landing_x": -5.0, "landing_z": 30.0, "hang_time": 20.0}
LINER = {"contact_type": "Perfect", "ball_power": 140.0, "vert_angle": 100.0, "max_height": 4.0,
         "swing_type": "Slap", "landing_x": 25.0, "landing_z": 50.0, "hang_time": 80.0}


def _baselines():
    b = Baselines(pool={"label": "test"}, xba_meta=dict(DEFAULT_XBA_META), weights=W)
    b.xba = {xba_key(b, c["contact_type"], c["ball_power"], c["vert_angle"]): CELL for c in (GROUND, LINER)}
    b.re24 = {"0:0": 0.5, "0:1": 0.9, "1:0": 0.27, "1:1": 0.5, "1:2": 0.65, "2:0": 0.1, "2:1": 0.2,
              "2:2": 0.3, "2:3": 0.45, "1:3": 0.9, "1:5": 1.1}
    b.arm = {"2:1B:RF:1": [40, 0, 0, 10, 30, 0]}  # runner on 2B, single to RF, 1 out: usually scores
    b.dp = {"SS:0:1": [40, 20]}
    return b


def _game():
    ev = lambda n, outs, bases, outcome, oop, result, runs=0: {  # noqa: E731
        "event_num": n, "inning": 1, "half": 0, "batting_team": "away", "outs": outs,
        "base_state_before": bases, "pa_end": 1, "pa_outcome": outcome, "outs_on_play": oop,
        "result_of_ab": result, "runs_on_play": runs, "swing": "Slap"}
    events = [ev(1, 0, 1, "OUT", 2, "Ground ball double Play"),  # 6-4-3, inning over after the next PA
              ev(2, 2, 0, "1B", 0, "Single"),
              ev(3, 1, 2, "1B", 0, "Single"),                    # runner on 2B thrown out at home
              ev(4, 2, 1, "OUT", 1, "Caught")]                   # 2 out before: no tag-up chance
    for e in events[2:]:
        e["inning"] = 2
    contacts = {1: {**GROUND, "fielder_char": "Yoshi", "fielder_pos": "SS", "fielder_bobble": "None"},
                2: {**LINER, "fielder_char": "DK", "fielder_pos": "RF", "fielder_bobble": "Fumble"},
                3: {**LINER, "fielder_char": "DK", "fielder_pos": "RF", "fielder_bobble": "None"}}
    runners = {1: [{"slot": "1B", "initial_base": 1, "result_base": 255, "out_type": "Force"},
                   {"slot": "batter", "initial_base": 0, "result_base": 255, "out_type": "Force"}],
               3: [{"slot": "2B", "initial_base": 2, "result_base": 255, "out_type": "Tag"},
                   {"slot": "batter", "initial_base": 0, "result_base": 1, "out_type": "None"}]}
    return events, contacts, runners


def test_credits_game():
    events, contacts, runners = _game()
    rows = credits(events, contacts, runners, _baselines())
    kinds = [(r["event_num"], r["kind"]) for r in rows]
    assert (1, "range") in kinds and (1, "dp") in kinds and (3, "arm") in kinds
    assert all(r["team"] == "home" for r in rows)
    dp = next(r for r in rows if r["kind"] == "dp")
    arm = next(r for r in rows if r["kind"] == "arm")
    assert dp["turned"] and dp["runs"] > 0 and dp["char"] == "Yoshi"
    assert arm["kill"] and arm["runs"] > 0 and arm["char"] == "DK"
    assert next(r for r in rows if r["event_num"] == 2)["misplay"] == "Fumble"


def test_credits_without_baselines():
    events, contacts, runners = _game()
    rows = credits(events, contacts, runners, None)
    assert {r["kind"] for r in rows} == {"range"} and all(r["runs"] == 0 and r["hits_saved"] is None for r in rows)


def test_credits_skip_bunts_and_no_fielder():
    events, contacts, runners = _game()
    contacts[1]["swing_type"] = "Bunt"
    contacts[2]["fielder_char"] = None
    rows = credits(events, contacts, runners, _baselines())
    assert {r["event_num"] for r in rows if r["kind"] == "range"} == {3}


def test_tally_by_char_and_position():
    events, contacts, runners = _game()
    t = tally(credits(events, contacts, runners, _baselines()), {("DK", "RF"): 4, ("Mario", "C"): 4})
    dk = t[("DK", "RF")]
    assert dk["balls"] == 2 and dk["arm_chances"] == 1 and dk["kills"] == 1 and dk["misplays"] == 1
    assert dk["batters"] == 4 and t[("Mario", "C")]["balls"] == 0
    assert t[("Yoshi", "SS")]["dps"] == 1 and t[("Yoshi", "SS")]["batters"] == 0


def test_swap_value_held_runner_pushes_trailer_back():
    # runner from 1st took 3rd, batter took 2nd on the throw (0 out, 2nd and 3rd); had he held
    # at 2nd, the batter would have stayed at 1st: 1st and 2nd, not a runner lost
    re24 = {"0:6": 1.9, "0:3": 1.5, "0:2": 1.1}
    assert swap_value(re24, 0, 6, 0, actual=3, alt=2) == 1.5


def test_swap_value_extra_base_pushes_leader_home():
    # runner from 1st held at 2nd behind a runner held at 3rd; had he taken 3rd, the lead
    # runner must have scored
    re24 = {"1:7": 1.6, "1:5": 1.2}
    assert swap_value(re24, 1, 7, 0, actual=2, alt=3) == 1 + 1.2


def test_after_inning_end_keeps_batter_on_base():
    from rio_stats.fielding import _after
    single = {"event_num": 1, "inning": 3, "half": 1, "outs": 2, "pa_outcome": "1B"}
    runner_out = [{"slot": "2B", "initial_base": 2, "result_base": 255}]  # community: no batter row
    assert _after([single], 0, runner_out) == (3, 1)
    batter_row = runner_out + [{"slot": "batter", "initial_base": 0, "result_base": 2}]  # local: took 2nd
    assert _after([single], 0, batter_row) == (3, 2)


def test_credits_subtract_position_center():
    events, contacts, runners = _game()
    b = _baselines()
    raw = credits(events, contacts, runners, b)
    b.field_center = {"RF": {"hits_saved": 0.1, "range_runs": 0.2, "arm_runs": 0.05, "dp_runs": 0.0}}
    got = credits(events, contacts, runners, b)
    for r0, r1 in zip(raw, got):
        shift = {"range": 0.2, "arm": 0.05}.get(r1["kind"], 0.0) if r1["pos"] == "RF" else 0.0
        assert abs(r0["runs"] - shift - r1["runs"]) < 1e-12
        if r1["kind"] == "range" and r1["pos"] == "RF":
            assert abs(r0["hits_saved"] - 0.1 - r1["hits_saved"]) < 1e-12


def test_a_homer_over_the_wall_is_nobodys_ball():
    from rio_stats.fielding import _balls
    ev = {"event_num": 1, "pa_end": 1, "pa_outcome": "HR", "batting_team": "away", "swing": "Slap"}
    stands = {"fielder_char": "Yoshi", "fielder_pos": "CF", "landing_y": 3.2}
    ground = {"fielder_char": "Yoshi", "fielder_pos": "CF", "landing_y": 0.1}
    assert list(_balls([ev], {1: stands})) == []
    assert [c for _, _, c, _ in _balls([ev], {1: ground})] == [ground]


def test_char_positions_backfill_waits_for_the_raw_cache(tmp_path):
    from rio_stats.community import backfill_char_positions
    from rio_stats.db import connect, get_meta
    conn = connect(tmp_path / "c.db")
    assert backfill_char_positions(conn, tmp_path / "missing") == 0
    assert not get_meta(conn, "char_positions")
