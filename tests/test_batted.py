import pytest

from rio_stats.batted import ball_type, bat_spot, bat_zone, describe, direction, flight


def raw(deg: float) -> float:
    """Degrees -> Rio's vertical angle units (4096 per turn, negatives wrapped)."""
    return (deg * 4096 / 360) % 4096


def contact(deg, peak, x=0.0, z=30.0, **kw):
    return {"vert_angle": raw(deg), "max_height": peak, "landing_x": x, "landing_z": z, **kw}


@pytest.mark.parametrize("launch, peak, dist, kind", [
    (5, 1.6, 27, "ground ball"),
    (-3, 1.2, 10, "ground ball"),
    (5, 3.0, 35, "line drive"),  # low, but it carried: a liner
    (15, 4.5, 40, "line drive"),
    (33, 16, 75, "fly ball"),
    (45, 16, 41, "pop-up"),
    (45, 24, 61, "fly ball"),  # steep but deep
    (None, None, None, None),
])
def test_flight(launch, peak, dist, kind):
    assert flight(launch, peak, dist) == kind


def test_the_out_settles_low_balls():
    low = contact(5, 1.6, z=24)
    assert ball_type(low) == "ground ball"
    assert ball_type(low, caught=True) == "line drive"  # snared before it bounced
    liner = contact(16, 2.5, z=23, fielder_pos="2B")
    assert ball_type(liner) == "line drive"
    assert ball_type(liner, caught=False) == "ground ball"  # an infielder threw him out: it bounced
    assert ball_type({**liner, "fielder_pos": "LF"}, caught=False) == "line drive"  # fell in front of left


def test_an_infielder_catching_a_steep_fly_is_a_pop_up():
    steep = contact(50, 23, z=52, fielder_pos="SS")
    assert ball_type(steep) == "fly ball"
    assert ball_type(steep, caught=True) == "pop-up"
    assert ball_type({**steep, "fielder_pos": "LF"}, caught=True) == "fly ball"


@pytest.mark.parametrize("x, z, where", [
    (-40, 40, "left"), (-15, 60, "left-center"), (0, 80, "center"), (15, 60, "right-center"), (40, 40, "right"),
    (None, 30, None), (0, 0, None),
])
def test_direction(x, z, where):
    assert direction(x, z) == where


def ev(result="None", outs_on_play=1, swing="Charge"):
    return {"result_of_ab": result, "outs_on_play": outs_on_play, "swing": swing}


def test_groundout_names_the_fielder():
    how = describe("OUT", ev("Out"), contact(5, 1.5, z=27, fielder_pos="SS"), {"out_type": "Force"})
    assert (how["label"], how["text"], how["type"]) == ("Groundout", "grounded out to short", "ground ball")


def test_air_outs_by_trajectory_with_the_catch():
    fly = describe("OUT", ev("Caught line-drive"), contact(38, 20, x=5, z=75, fielder_pos="CF",
                                                            fielder_action="Sliding"), {"out_type": "Caught"})
    assert (fly["label"], fly["text"], fly["catch"]) == ("Flyout", "flied out to center on a sliding catch", "sliding")
    liner = describe("OUT", ev("Caught"), contact(6, 1.8, z=25, fielder_pos="3B", fielder_jump=1),
                     {"out_type": "Caught"})
    assert liner["text"] == "lined out to third on a leaping catch"
    pop = describe("OUT", ev("Caught line-drive"), contact(48, 15, z=35, fielder_pos="C"), {"out_type": "Caught"})
    assert (pop["label"], pop["text"]) == ("Pop out", "popped out to the catcher")


def test_foul_out_and_double_play():
    foul = describe("OUT", ev("Foul catch"), contact(44, 11, x=-30, z=20, fielder_pos="3B"), {"out_type": "Caught"})
    assert (foul["label"], foul["text"]) == ("Foul out", "fouled out to third")
    gidp = describe("OUT", ev("Ground ball double Play", 2), contact(6, 1.7, z=28, fielder_pos="SS"),
                    {"out_type": "Force"})
    assert (gidp["label"], gidp["text"]) == ("Double play", "grounded into a double play to short")


def test_a_batter_thrown_out_after_a_ball_dropped():
    how = describe("OUT", ev(), contact(16, 5.0, x=-30, z=45, fielder_pos="LF"),
                   {"out_type": "Force", "out_location": 1})
    assert how["text"] == "was thrown out at first by the left fielder"


def test_community_plays_fall_back_on_rios_result():
    # Community files carry no batter runner, so Rio's result says whether it was caught.
    how = describe("OUT", ev("Caught line-drive"), contact(35, 18, z=70, fielder_pos="RF"))
    assert how["text"] == "flied out to right"
    how = describe("OUT", ev("Out"), contact(5, 1.5, z=27, fielder_pos="2B"))
    assert how["text"] == "grounded out to second"
    assert describe("OUT", ev(), None)["text"] == "was retired"


@pytest.mark.parametrize("swing, text", [
    ("None", "struck out looking"), ("Charge", "struck out swinging"), ("Bunt", "struck out bunting"),
    (None, "struck out"),
])
def test_strikeouts(swing, text):
    assert describe("K", ev("Strikeout", swing=swing))["text"] == text


def test_hits_say_how_and_where():
    how = describe("1B", ev("Single", 0), contact(12, 4, x=-35, z=40, fielder_pos="LF"))
    assert (how["label"], how["text"], how["direction"]) == ("Single", "singled on a line drive to left", "left")
    hr = describe("HR", ev("HR", 0), contact(42, 30, x=25, z=85))
    assert hr["text"] == "homered on a fly ball to right-center"


def test_other_outcomes():
    fc = describe("FC", ev("Out"), contact(5, 1.5, fielder_pos="SS"))
    assert fc["text"] == "hit into a fielder's choice to short"
    # Blame the fielder only when he bobbled it; otherwise say where the ball went.
    assert describe("ROE", ev("Error - Input", 0), contact(9, 2.2, fielder_pos="SS"))["text"] == \
        "reached on an error on a ground ball to short"
    assert describe("ROE", ev("Error - Input", 0), contact(9, 2.2, fielder_pos="SS", fielder_bobble="Fumble"))[
        "text"] == "reached on an error by the shortstop"
    assert describe("SF", ev("SacFly"), contact(35, 21, z=82, fielder_pos="CF"), {"out_type": "Caught"})["text"] == \
        "hit a sacrifice fly to center"
    assert describe("BB", ev("Walk (BB)", 0))["text"] == "walked"


def test_double_and_triple_plays_say_how():
    lined = describe("OUT", ev("Caught", 2), contact(12, 3.5, z=30, fielder_pos="SS"), {"out_type": "Caught"})
    assert (lined["label"], lined["text"]) == ("Double play", "lined into a double play to short")
    fly = describe("OUT", ev(outs_on_play=2), contact(16, 5.0, x=-30, z=45, fielder_pos="LF"), {"out_type": "Force"})
    assert fly["text"] == "hit into a double play to left"  # not "grounded": the ball was in the air
    triple = describe("OUT", ev("Out", 3), contact(5, 1.5, z=27, fielder_pos="3B"), {"out_type": "Force"})
    assert (triple["label"], triple["text"]) == ("Triple play", "grounded into a triple play to third")


def test_bunts():
    # Rio writes a bunt as contact with no swing.
    bunt = {"swing_type": "None"}
    assert describe("K", ev("Strikeout", swing="None"), contact(-5, 1.2, z=6, **bunt))["text"] == "struck out bunting"
    assert describe("K", ev("Strikeout", swing="None"))["text"] == "struck out looking"
    out = describe("OUT", ev("Out", swing="None"), contact(80, 2.7, z=2, fielder_pos="C", **bunt),
                   {"out_type": "Force", "out_location": 1})
    assert (out["bunt"], out["label"], out["text"]) == (True, "Groundout", "grounded out on a bunt to the catcher")
    hit = describe("1B", ev("Single", 0, swing="None"), contact(-3, 1.2, x=-5, z=6, fielder_pos="3B", **bunt))
    assert hit["text"] == "singled on a bunt to third"
    # A bunt that reaches safely parses as a single (or, with a runner out, a fielder's choice).
    safe = describe("1B", ev("Bunt", 0, swing="None"), contact(-3, 1.2, z=6, fielder_pos="P", **bunt),
                    {"out_type": "None", "result_base": 1})
    assert (safe["bunt"], safe["label"], safe["text"]) == (True, "Single", "singled on a bunt to the pitcher")
    fc = describe("FC", ev("Bunt", 1, swing="None"), contact(-3, 1.2, z=6, fielder_pos="P", **bunt),
                  {"out_type": "None", "result_base": 1})
    assert fc["text"] == "bunted into a fielder's choice to the pitcher"
    sac = describe("SH", ev("Bunt", 1, swing="None"), contact(-3, 1.2, z=6, fielder_pos="P", **bunt),
                   {"out_type": "Force", "result_base": 255})
    assert sac["text"] == "laid down a sacrifice bunt"


def test_a_fielders_choice_on_an_infield_liner_bounced():
    how = describe("FC", ev("Out"), contact(15, 2.6, z=24, fielder_pos="SS"), {"out_type": "None"})
    assert (how["type"], how["flight"]) == ("ground ball", "line drive")


def test_type_is_settled_by_the_play_but_flight_is_not():
    how = describe("OUT", ev("Caught"), contact(5, 1.6, z=24, fielder_pos="3B"), {"out_type": "Caught"})
    assert (how["type"], how["flight"]) == ("line drive", "ground ball")


@pytest.mark.parametrize("bobble, blamed", [
    ("None", False), (None, False), ("Slide/stun lock", False),  # 0xFF decodes to "None"; code 1 isn't a bobble
    ("Fumble", True), ("Bobble", True), ("Fireball", True), ("Garlic knockout", True),
])
def test_which_bobble_codes_blame_the_fielder(bobble, blamed):
    how = describe("ROE", ev("Error - Input", 0), contact(9, 2.2, fielder_pos="SS", fielder_bobble=bobble))
    assert how["text"] == ("reached on an error by the shortstop" if blamed
                           else "reached on an error on a ground ball to short")


def test_a_bobbled_ball_doesnt_name_the_fielder():
    how = describe("OUT", ev("Caught line-drive"), contact(38, 20, z=75, fielder_pos="CF", fielder_bobble="Bobble"),
                   {"out_type": "Caught"})
    assert (how["label"], how["text"], how["fielder"]) == ("Flyout", "flied out", "CF")


def test_bat_spot_folds_by_hand_so_positive_is_toward_the_hands():
    # A lefty's "Right" contacts (over 100) and a righty's "Left" ones (under 100) are his hands side.
    assert bat_spot(100, "Left") == 0 and bat_spot(100, "Right") == 0
    assert bat_spot(170, "Left") == 70 and bat_spot(30, "Right") == 70
    assert bat_spot(80, "Left") == -20 and bat_spot(120, "Right") == -20
    assert bat_spot(150, None) is None and bat_spot(None, "Left") is None


def test_bat_zone_names_the_side_of_the_bat():
    assert bat_zone("Perfect", "Left") == "sweet" and bat_zone("Perfect", None) == "sweet"
    assert bat_zone("Sour - Right", "Left") == "sour_hands"
    assert bat_zone("Sour - Left", "Right") == "sour_hands"
    assert bat_zone("Nice - Left", "Left") == "nice_end"
    assert bat_zone("Nice - Right", "Right") == "nice_end"
    assert bat_zone("Nice - Left", None) is None and bat_zone(None, "Left") is None
