"""How a plate appearance ended, in baseball words: the batted-ball type, who fielded
it, where it went, and a line like "flied out to center" or "singled on a line drive
to left". Pure functions over an event row, its contact row and the batter's runner row.

Rio's own result names can't be read literally: "Caught line-drive" is mostly fly
balls to the outfield, and "Caught" is liners snared by infielders. So the type comes
from the ball's flight, and the recorded out settles the low balls where flight
alone is ambiguous: a ball caught on the fly wasn't a grounder, and a batter forced
or tagged out on a low ball hit it on the ground.

Thresholds are in degrees and Rio field units, set on outs whose answer is known:
caught balls (in the air) against batters forced or tagged out (on the ground).
"""

import math

from .baselines import launch_deg

GROUND_ANGLE = 10.0  # grounders leave the bat under this...
GROUND_PEAK = 2.5  # ...and never get this high (Rio groundouts peak at 1.2-2.4)
LINE_ANGLE = 25.0  # liners below this; fly balls above (MLB uses the same split)
POPUP_ANGLE = 40.0  # pop-ups go up at least this steeply...
POPUP_DISTANCE = 50.0  # ...and come down inside this, on the infield or just past it
BALL_TYPES = ("ground ball", "line drive", "fly ball", "pop-up")
INFIELD = ("P", "C", "1B", "2B", "3B", "SS")
CAUGHT_RESULTS = {"Caught", "Caught line-drive", "Foul catch", "SacFly"}
GROUNDED_RESULTS = {"Out", "Ground ball double Play"}
# "flied out to center", "grounded out to short"
TO = {"P": "the pitcher", "C": "the catcher", "1B": "first", "2B": "second", "3B": "third", "SS": "short",
      "LF": "left", "CF": "center", "RF": "right"}
# "reached on an error by the shortstop"
NOUN = {"P": "pitcher", "C": "catcher", "1B": "first baseman", "2B": "second baseman", "3B": "third baseman",
        "SS": "shortstop", "LF": "left fielder", "CF": "center fielder", "RF": "right fielder"}
BASE = {1: "first", 2: "second", 3: "third", 4: "home"}
HIT_VERB = {"1B": "singled", "2B": "doubled", "3B": "tripled", "HR": "homered"}
LABEL = {"1B": "Single", "2B": "Double", "3B": "Triple", "HR": "Home run", "BB": "Walk", "HBP": "Hit by pitch",
         "K": "Strikeout", "SF": "Sac fly", "SH": "Sac bunt", "ROE": "Reached on error", "FC": "Fielder's choice",
         "OUT": "Out"}
OUT_LABEL = {"ground ball": "Groundout", "line drive": "Lineout", "fly ball": "Flyout", "pop-up": "Pop out"}
OUT_VERB = {"ground ball": "grounded out", "line drive": "lined out", "fly ball": "flied out", "pop-up": "popped out"}
INTO_VERB = {"line drive": "lined", "fly ball": "flied", "pop-up": "popped"}  # "lined into a double play"
BUNT_SWINGS = {"None", "Bunt"}  # contact with no swing is a bunt
# Fielder Bobble values that mean no mishandled ball: Rio's 0 and 0xFF, and code 1
# ("Slide/stun lock"), which its tracker never logs as a bobble.
NO_BOBBLE = {None, "None", "Slide/stun lock"}


# Where on the bat the ball was met. Rio's contact_absolute runs 0-200 with 100 the sweet
# spot (its "Perfect"), under 100 its "Left" contacts and over 100 its "Right". Folded by
# batting hand, one side reaches 100 from the sweet spot and holds nearly every sour ball
# while the other stops near 60. This reflects the sweet spot being closer to
# the end of the bat. A lefty's "Right" is his hands side, a
# righty's "Left".
BAT_ZONES = ("sour_end", "nice_end", "sweet", "nice_hands", "sour_hands")


def _hands_word(hand: str | None) -> str | None:
    return {"Left": "Right", "Right": "Left"}.get(hand or "")


def bat_spot(contact_absolute: float | None, hand: str | None) -> float | None:
    """Where the ball met the bat, -100..100: 0 the sweet spot, positive toward the batter's
    hands, negative toward the end of the bat. None without the hand."""
    if contact_absolute is None or hand not in ("Left", "Right"):
        return None
    return round((contact_absolute - 100) * (1 if hand == "Left" else -1), 2)


def bat_zone(contact_type: str | None, hand: str | None) -> str | None:
    """Rio's contact (Sour/Nice - Left/Right, Perfect) as a zone on the bat, by hand."""
    if contact_type == "Perfect":
        return "sweet"
    hands = _hands_word(hand)
    if not contact_type or not hands or " - " not in contact_type:
        return None
    quality, side = contact_type.split(" - ", 1)
    if quality not in ("Sour", "Nice"):
        return None
    return f"{quality.lower()}_{'hands' if side == hands else 'end'}"


def flight(launch: float | None, peak: float | None, distance: float | None) -> str | None:
    """Ground ball, line drive, fly ball or pop-up, from the ball's flight alone."""
    if launch is None:
        return None
    if launch < GROUND_ANGLE and peak is not None and peak < GROUND_PEAK:
        return "ground ball"
    if launch < LINE_ANGLE:
        return "line drive"
    if launch >= POPUP_ANGLE and distance is not None and distance < POPUP_DISTANCE:
        return "pop-up"
    return "fly ball"


def direction(x: float | None, z: float | None) -> str | None:
    """Where a ball went, from where it first came down (x < 0 is left field)."""
    if x is None or z is None or (x == 0 and z == 0):
        return None
    a = math.degrees(math.atan2(x, z))
    return "left" if a < -27 else "left-center" if a < -9 else "center" if a <= 9 else "right-center" if a <= 27 \
        else "right"


def _caught(outcome: str | None, result: str | None, out_type: str | None) -> bool | None:
    """Whether the ball was caught on the fly (True) or not (False); None when nothing
    says. A batter safe on a fielder's choice wasn't caught. Community files have no
    batter runner, so there Rio's result decides."""
    if outcome == "FC":
        return False
    if outcome not in ("OUT", "SF"):
        return None
    if out_type == "Caught":
        return True
    if out_type in ("Force", "Tag"):
        return False
    if result in CAUGHT_RESULTS:
        return True
    if result in GROUNDED_RESULTS:
        return False
    return None


def _flight_of(contact: dict | None) -> tuple[str | None, float | None]:
    """The ball's flight type and launch angle (degrees)."""
    if not contact or contact.get("vert_angle") is None:
        return None, None
    launch = launch_deg(contact["vert_angle"])
    x, z = contact.get("landing_x"), contact.get("landing_z")
    distance = math.hypot(x, z) if x is not None and z is not None else None
    return flight(launch, contact.get("max_height"), distance), launch


def ball_type(contact: dict | None, *, caught: bool | None = None) -> str | None:
    """The batted-ball type, with the play settling what flight leaves ambiguous: a ball
    caught on the fly wasn't a grounder; a liner an infielder fielded without catching
    it bounced first; a fly ball an infielder caught going up steeply was a pop-up.

    Only outs (and fielder's choices) get settled, never hits, so this is for words,
    not for rates by type: those use `flight` alone."""
    kind, launch = _flight_of(contact)
    if caught is True:
        if kind == "ground ball":
            return "line drive"
        if kind == "fly ball" and contact.get("fielder_pos") in INFIELD and launch >= POPUP_ANGLE:
            return "pop-up"
    if caught is False and kind == "line drive" and contact.get("fielder_pos") in INFIELD:
        return "ground ball"
    return kind


def describe(outcome: str | None, event: dict, contact: dict | None = None, batter: dict | None = None) -> dict:
    """How a plate appearance ended: {type, flight, bunt, fielder, direction, catch,
    label, text}.

    `event` is the PA's last events row, `contact` its contacts row and `batter` the
    batter's runners row (any may be missing for community games). `text` reads after
    the batter's name: "lined out to second on a leaping catch", "struck out looking".
    `type` is settled by the play (for words); `flight` is from the ball alone (for
    rates by type). Rio writes a bunt as contact with no swing.
    """
    result = event.get("result_of_ab")
    c = contact or {}
    bunt = bool(contact) and (c.get("swing_type") or event.get("swing")) in BUNT_SWINGS
    caught = _caught(outcome, result, (batter or {}).get("out_type"))
    kind = ball_type(contact, caught=caught) if outcome not in ("K", "BB", "HBP") else None
    if caught is None and outcome == "OUT" and kind:
        caught = kind != "ground ball"  # an out with nothing else recorded
    pos = c.get("fielder_pos") if c.get("fielder_pos") in TO else None
    # A fielder who bobbled the ball may not be the one who made the play.
    bobbled = c.get("fielder_bobble") not in NO_BOBBLE
    to = f" to {TO[pos]}" if pos and not bobbled else ""
    outs = event.get("outs_on_play") or 0
    out = {"type": kind, "flight": _flight_of(contact)[0] if kind else None, "bunt": bunt, "fielder": pos,
           "direction": None, "catch": None, "label": LABEL.get(outcome, outcome), "text": None}

    if outcome == "K":
        swing = event.get("swing")
        out["text"] = ("struck out bunting" if bunt or swing == "Bunt" else "struck out looking" if swing == "None"
                       else "struck out swinging" if swing else "struck out")
    elif outcome == "BB":
        out["text"] = "walked"
    elif outcome == "HBP":
        out["text"] = "was hit by a pitch"
    elif outcome in HIT_VERB and bunt:
        out["text"] = f"{HIT_VERB[outcome]} on a bunt{to}"
    elif outcome in HIT_VERB:
        where = out["direction"] = direction(c.get("landing_x"), c.get("landing_z"))
        out["text"] = HIT_VERB[outcome] + (f" on a {kind}" if kind else "") + (f" to {where}" if where else "")
    elif outcome == "SF":
        out["text"] = f"hit a sacrifice fly{to}"
    elif outcome == "SH":  # a bunt that reached safely is a single or a fielder's choice
        out["text"] = "laid down a sacrifice bunt"
    elif outcome == "FC":
        out["text"] = f"{'bunted' if bunt else 'hit'} into a fielder's choice{to}"
    elif outcome == "ROE":
        if pos and bobbled:
            out["text"] = f"reached on an error by the {NOUN[pos]}"
        else:
            out["text"] = "reached on an error" + (f" on a {kind}" if kind else "") + (f" to {TO[pos]}" if pos else "")
    elif outcome == "OUT":
        if result == "Foul catch":
            out["label"], out["text"] = "Foul out", f"fouled out{to}"
        elif outs >= 2 or result == "Ground ball double Play":
            play = "triple play" if outs >= 3 else "double play"
            verb = ("bunted" if bunt else INTO_VERB.get(kind, "lined") if caught
                    else "grounded" if kind == "ground ball" else "hit")
            out["label"], out["text"] = play.capitalize(), f"{verb} into a {play}{to}"
        elif bunt:
            out["label"], out["text"] = ("Pop out", f"popped out on a bunt{to}") if caught \
                else ("Groundout", f"grounded out on a bunt{to}")
        elif caught and kind:
            out["label"], out["text"] = OUT_LABEL[kind], f"{OUT_VERB[kind]}{to}"
        elif caught is False and kind == "ground ball":
            out["label"], out["text"] = "Groundout", f"grounded out{to}"
        elif caught is False:
            base = BASE.get((batter or {}).get("out_location")) or "first"
            out["text"] = f"was thrown out at {base}" + (f" by the {NOUN[pos]}" if pos and not bobbled else "")
        else:
            out["text"] = "was retired"
        catch = "sliding" if c.get("fielder_action") == "Sliding" else "leaping" if c.get("fielder_jump") else None
        if caught and catch and not bunt:
            out["catch"] = catch
            out["text"] += f" on a {catch} catch"
    else:
        out["text"] = LABEL.get(outcome, outcome or "").lower() or None
    return out
