"""Normalize a Project Rio stat file (decoded or raw) into table rows.

Local files are read in their decoded form (names already resolved); community
files from the Project Rio API arrive raw (numeric codes). Both produce the same
GameRecord, whose dict keys are exactly the SQLite column names in db.py.
"""

import re
import time
from dataclasses import dataclass, field

from . import codes
from .codes import name

GAME_COLS = (
    "game_id", "source", "start_ts", "end_ts", "stadium", "away_player", "home_player",
    "away_score", "home_score", "innings_selected", "innings_played", "quitter",
    "netplay", "tag_set_id", "version", "my_side", "file_path", "n_events",
)

OFFENSE = {
    "At Bats": "at_bats", "Hits": "hits", "Singles": "singles", "Doubles": "doubles",
    "Triples": "triples", "Homeruns": "homeruns", "Successful Bunts": "successful_bunts",
    "Sac Flys": "sac_flys", "Strikeouts": "strikeouts", "Walks (4 Balls)": "walks_bb",
    "Walks (Hit)": "walks_hbp", "RBI": "rbi", "Bases Stolen": "bases_stolen",
    "Star Hits": "star_hits",
}
DEFENSE = {
    "Batters Faced": "batters_faced", "Runs Allowed": "runs_allowed",
    "Earned Runs": "earned_runs", "Batters Walked": "batters_walked",
    "Batters Hit": "batters_hit", "Hits Allowed": "hits_allowed",
    "HRs Allowed": "hrs_allowed", "Pitches Thrown": "pitches_thrown", "Stamina": "stamina",
    "Was Pitcher": "was_pitcher", "Strikeouts": "strikeouts_pitched",
    "Star Pitches Thrown": "star_pitches_thrown", "Big Plays": "big_plays",
    "Outs Pitched": "outs_pitched",
}
CHAR_COLS = (
    "game_id", "team", "roster_loc", "player", "char", "captain", "superstar",
    "fielding_hand", "batting_hand", *OFFENSE.values(), *DEFENSE.values(),
)

# Time at each position: batters faced while there. Local files call it "Batters Per
# Position"; community files the same count "Pitches Per Position" (its sums equal the
# team's batters faced, not its pitches).
POSITION_COLS = ("game_id", "team", "roster_loc", "char", "position", "batters")
POSITION_KEYS = ("Batters Per Position", "Pitches Per Position")

EVENT_COLS = (
    "game_id", "event_num", "inning", "half", "batting_team", "outs", "balls", "strikes",
    "away_score", "home_score", "away_stars", "home_stars", "star_chance",
    "pitcher_char", "pitcher_player", "batter_char", "batter_player", "catcher_char",
    "pitcher_roster_loc", "batter_roster_loc", "pitcher_stamina", "chem_links", "rbi",
    "outs_on_play", "result_of_ab", "base_state_before", "runs_on_play", "pa_end",
    "pa_outcome", "pickoff", "swing",
    # 1 on a stand-in PA that parse.fill_skipped_pas added where Rio logged nothing.
    "inferred",
    # The pitch itself, on every pitch (whiffs and takes too); `contact` = the bat met it.
    "pitch_type", "charge_type", "star_pitch", "pitch_speed", "in_zone", "contact",
)

# Bump when parsing changes what lands in the tables: the next ingest re-parses every
# local game. Community games keep the parse they were synced with.
PARSE_VERSION = 13

# Rio 2.3 changed several codes or their meanings. Keep the legacy tables for
# earlier games, including older records recreated by the community API.
RESULT_OF_AB_23 = {
    **codes.RESULT_OF_AB, 5: "Caught line-drive", 6: "Caught",
    11: "Error", 12: "Batter safe, throw elsewhere",
}
CONTACT_SECONDARY_23 = {
    **codes.CONTACT_SECONDARY, 11: "Error", 12: "Batter safe, throw elsewhere", 255: "None",
}
CHARGE_TYPE_23 = {**codes.CHARGE_TYPE, 1: "Charged Captain Star"}
MOONSHOT_CODES = {"None": 0, "Moonshot": 1, "Failed Moonshot": 2}

# stat-file key -> (column, kind); kind: "f" float, "i" int, or a codes table
CONTACT_FIELDS = {
    "Type of Contact": ("contact_type", codes.CONTACT_TYPE),
    "Charge Power Up": ("charge_power_up", "f"),
    "Charge Power Down": ("charge_power_down", "f"),
    "Star Swing Five-Star": ("star_swing_five_star", "i"),
    "Input Direction - Push/Pull": ("push_pull", codes.PUSH_PULL),
    "Frame of Swing Upon Contact": ("frame_of_swing", "f"),
    "Ball Power": ("ball_power", "f"),
    "Vert Angle": ("vert_angle", "f"),
    "Horiz Angle": ("horiz_angle", "f"),
    "Contact Absolute": ("contact_absolute", "f"),
    "Contact Quality": ("contact_quality", "f"),
    "Ball Velocity - X": ("velocity_x", "f"),
    "Ball Velocity - Y": ("velocity_y", "f"),
    "Ball Velocity - Z": ("velocity_z", "f"),
    "Ball Landing Position - X": ("landing_x", "f"),
    "Ball Landing Position - Y": ("landing_y", "f"),
    "Ball Landing Position - Z": ("landing_z", "f"),
    "Ball Max Height": ("max_height", "f"),
    "Ball Hang Time": ("hang_time", "f"),
    "Contact Result - Primary": ("primary_result", codes.CONTACT_PRIMARY),
    "Contact Result - Secondary": ("secondary_result", codes.CONTACT_SECONDARY),
}
# The fielder who first played the ball ("First Fielder" inside Contact).
FIELDER_FIELDS = {
    "Fielder Position": ("fielder_pos", codes.FIELDER_POSITION),
    "Fielder Character": ("fielder_char", codes.CHAR_NAME),
    "Fielder Action": ("fielder_action", codes.FIELDER_ACTION),
    "Fielder Jump": ("fielder_jump", "i"),
    "Fielder Bobble": ("fielder_bobble", codes.FIELDER_BOBBLE),
    "Fielder Position - X": ("fielder_x", "f"),
    "Fielder Position - Z": ("fielder_z", "f"),
}
PITCH_FIELDS = {
    "Pitch Type": ("pitch_type", codes.PITCH_TYPE),
    "Charge Type": ("charge_type", codes.CHARGE_TYPE),
    "Star Pitch": ("star_pitch", "i"),
    "Pitch Speed": ("pitch_speed", "f"),
    "In Strikezone": ("in_zone", "i"),
    "Type of Swing": ("swing_type", codes.SWING_TYPE),
    # On the pitch, even when the swing misses. Stored on the contact row: where the bat was
    # when it met the ball. Metres, the same field scale as a landing point.
    "Bat Contact Pos - X": ("bat_x", "f"),
    "Bat Contact Pos - Z": ("bat_z", "f"),
}
CONTACT_COLS = (
    "game_id", "event_num",
    *(c for c, _ in PITCH_FIELDS.values()),
    *(c for c, _ in CONTACT_FIELDS.values()),
    *(c for c, _ in FIELDER_FIELDS.values()),
)

RUNNER_SLOTS = {"Runner Batter": "batter", "Runner 1B": "1B", "Runner 2B": "2B", "Runner 3B": "3B"}
RUNNER_COLS = (
    "game_id", "event_num", "slot", "char", "initial_base", "result_base", "out_type",
    "out_location", "steal",
)

PA_OUTCOMES = ("1B", "2B", "3B", "HR", "BB", "HBP", "K", "OUT", "SF", "SH", "ROE", "FC")
# Player names Rio has written for the same player: early local files call the CPU "CPU_bot".
PLAYER_ALIASES = {"CPU_bot": "CPU"}
HIT_OUTCOMES = {"Single": "1B", "Double": "2B", "Triple": "3B", "HR": "HR", "Homerun": "HR"}
OUT_RESULTS = {"Caught", "Caught line-drive", "Foul catch", "Out", "Ground ball double Play"}
BATTER_OUT = 255


@dataclass
class GameRecord:
    game: dict
    char_games: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    contacts: list[dict] = field(default_factory=list)
    runners: list[dict] = field(default_factory=list)
    char_positions: list[dict] = field(default_factory=list)


def positions_from(defensive: dict) -> dict[str, int]:
    """Batters faced at each position from a character's Defensive Stats, summed over
    the list's entries, zero counts dropped."""
    out: dict[str, int] = {}
    for key in POSITION_KEYS:
        if key in defensive:
            for entry in defensive[key] or ():
                for pos, n in (entry or {}).items():
                    out[pos] = out.get(pos, 0) + int(n or 0)
            break
    return {pos: n for pos, n in out.items() if n}


def _epoch(v) -> int | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return int(v)
    if re.fullmatch(r"\d+", v):
        return int(v)
    return int(time.mktime(time.strptime(v, "%a %b %d %H:%M:%S %Y")))


def uses_23_format(version: str | None) -> bool:
    match = re.match(r"(\d+)\.(\d+)", version or "")
    return bool(match and tuple(map(int, match.groups())) >= (2, 3))


def stat_game_id(stat: dict) -> int:
    """The client writes GameID as hex starting in 2.3. The API's GameId is decimal."""
    value = stat.get("GameID", stat.get("GameId"))
    if isinstance(value, str) and "GameID" in stat and uses_23_format(stat.get("Version")):
        game_id = int(value, 16)
        if not 0 < game_id < 1 << 52:
            raise ValueError(f"invalid 52-bit game ID: {value!r}")
        return game_id
    return int(value)


def _num(v, kind):
    if v is None or v == "":
        return None
    if isinstance(kind, dict):
        return name(kind, v)
    try:
        return float(v) if kind == "f" else int(float(v))
    except (TypeError, ValueError):
        return None


def _roster(d: dict) -> dict[tuple[str, int], dict]:
    """Map (team, roster_loc) -> raw roster entry; accepts both roster key styles."""
    out = {}
    for key, entry in d["Character Game Stats"].items():
        m = re.fullmatch(r"(Away|Home) Roster (\d)", key) or re.fullmatch(r"Team (\d) Roster (\d)", key)
        if not m:
            continue
        team = {"Away": "away", "Home": "home", "0": "away", "1": "home"}[m.group(1)]
        out[(team, int(m.group(2)))] = entry
    return out


EVENT_PITCH_FIELDS = ("Pitch Type", "Charge Type", "Star Pitch", "Pitch Speed", "In Strikezone")


def _pitch_cols(pitch: dict | None, pitch_fields: dict) -> dict:
    """The pitch's own fields for its events row. None without a Pitch (a pickoff throw)."""
    out = {pitch_fields[k][0]: (_num(pitch.get(k), pitch_fields[k][1]) if pitch else None)
           for k in EVENT_PITCH_FIELDS}
    out["contact"] = int(bool(pitch.get("Contact"))) if pitch else None
    return out


def _quitter(v) -> str | None:
    if v in (None, 255, "255", "None", ""):
        return None
    return {0: "away", 1: "home", "0": "away", "1": "home"}.get(v, str(v).lower())


def _ended_pa(e: dict, nxt: dict | None = None) -> bool:
    """A PA ends on any recorded result, or when the batter moves on a non-foul ball,
    unless the next event is the same batter in the same half with the same outs and
    a higher count: Rio can tag a foul ball Fair and show the batter running even
    though the PA continues."""
    if name(codes.RESULT_OF_AB, e.get("Result of AB")) != "None":
        return True
    if nxt and all(int(nxt[k]) == int(e[k]) for k in ("Inning", "Half Inning", "Batter Roster Loc", "Outs")) \
            and int(nxt["Balls"]) + int(nxt["Strikes"]) > int(e["Balls"]) + int(e["Strikes"]):
        return False
    batter = e.get("Runner Batter") or {}
    contact = (e.get("Pitch") or {}).get("Contact") or {}
    primary = name(codes.CONTACT_PRIMARY, contact.get("Contact Result - Primary")) if contact else None
    return _num(batter.get("Runner Result Base"), "i") in (1, 2, 3, 4, BATTER_OUT) and primary != "Foul"


def _after_play(e: dict) -> tuple[int, int, int, dict[int, object]]:
    """Outs, away and home score, and who is on each base once e's play is over, from
    its runners' result bases (these match the next event's recorded state)."""
    outs = int(e["Outs"]) + int(e.get("Num Outs During Play") or 0)
    runs, on = 0, {}
    for slot in RUNNER_SLOTS:
        r = e.get(slot)
        if not r:
            continue
        base = _num(r.get("Runner Result Base"), "i")
        if base == 4:
            runs += 1
        elif base in (1, 2, 3):
            on[base] = r.get("Runner Char Id")
    away, home = int(e["Away Score"]), int(e["Home Score"])
    if int(e["Half Inning"]) == 0:
        away += runs
    else:
        home += runs
    return outs, away, home, on


def repair_stale_events(events: list[dict]) -> list[dict]:
    """Fix events written with the previous plate appearance's starting state.

    Rio occasionally writes the first event of a plate appearance (a pitch, a pickoff,
    or a whole first-pitch PA) with the previous batter, count, outs, score and runners.
    The true starting state is where the previous play left things; where each runner
    ends up on this event is read from the next one.
    """
    out = [dict(e) for e in events]
    state_keys = ("Inning", "Half Inning", "Batter Roster Loc", "Outs", "Away Score", "Home Score")
    for i in range(1, len(out) - 1):
        prev, e, nxt = out[i - 1], out[i], out[i + 1]
        if not _ended_pa(prev, e):
            continue
        if any(prev[k] != e[k] for k in state_keys):
            continue
        if (nxt["Inning"], nxt["Half Inning"]) != (e["Inning"], e["Half Inning"]):
            continue
        e["Batter Roster Loc"] = (int(e["Batter Roster Loc"]) + 1) % 9
        e["Balls"] = e["Strikes"] = 0
        e["Outs"], e["Away Score"], e["Home Score"], on = _after_play(prev)
        at_next = {nxt[f"Runner {b}B"].get("Runner Char Id"): b for b in (1, 2, 3) if nxt.get(f"Runner {b}B")}
        for base in (1, 2, 3):
            e.pop(f"Runner {base}B", None)
        for base, char in on.items():
            e[f"Runner {base}B"] = {"Runner Char Id": char, "Runner Initial Base": base,
                                   "Runner Result Base": at_next.get(char), "Out Type": "None", "Steal": "None"}
        if "Runner Batter" in e:
            e["Runner Batter"] = {**e["Runner Batter"], "Runner Char Id": None}
    return out


def _put_out(runner: dict) -> bool:
    return runner.get("Out Type") is not None and name(codes.OUT_TYPE, runner["Out Type"]) != "None"


def pa_outcome(result: str, batter: dict | None, outs_on_play: int = 0, runners: tuple[dict, ...] = ()) -> str:
    """Classify a plate-appearance-ending event.

    Rio leaves Result of AB as "None" on some fair balls; the batter's result base
    then decides: safe with no out on the play is a hit of that many bases, safe
    with an out is a fielder's choice, never reaching is an out. Reconciled against
    box-score hits. Rio also writes "Out" when a runner is put out and the batter is
    safe (secondary result "Batter safe, runner out"): that's a fielder's choice too.
    Local files show it in the batter's Out Type; community files have no batter
    runner, but one out on the play that put out a base runner can't be the batter's.

    A bunt is a single when the batter reached with no out on the play (the box still
    counts it as a Successful Bunt, not a hit), a fielder's choice when he reached and
    a runner was out, and a sacrifice otherwise.
    """
    result_base = _num(batter.get("Runner Result Base"), "i") if batter else None
    runner_out = any(_put_out(r) for r in runners)
    if result in HIT_OUTCOMES:
        return HIT_OUTCOMES[result]
    if "HBP" in result:
        return "HBP"
    if result.startswith("Walk") or result == "BB":
        return "BB"
    if result == "Strikeout":
        return "K"
    if result == "SacFly":
        return "SF"
    if result == "Bunt":
        # Community files have no batter runner: no out on the play means he reached, and
        # with one out it was a runner's if a runner was put out.
        reached = result_base in (1, 2, 3, 4) if batter else outs_on_play == 0 or (outs_on_play == 1 and runner_out)
        return ("1B" if not outs_on_play else "FC") if reached else "SH"

    if result.startswith("Error"):
        return "ROE"
    if result == "Batter safe, throw elsewhere":
        return "FC"
    if result == "Out" and outs_on_play:
        batter_safe = batter and name(codes.OUT_TYPE, batter.get("Out Type")) == "None"
        if batter_safe or (outs_on_play == 1 and runner_out):
            return "FC"
    if result in OUT_RESULTS:
        return "OUT"
    if result == "None":
        if result_base == BATTER_OUT:
            return "OUT"
        if result_base in (1, 2, 3, 4) and outs_on_play == 0:
            return ("1B", "2B", "3B", "HR")[result_base - 1]
        if result_base in (1, 2, 3, 4):
            return "FC"
        return "OUT"  # the batter never reached
    return "FC"


def parse_game(
    d: dict,
    *,
    source: str,
    me: str | None,
    file_path: str | None = None,
    tag_set_id: int | None = None,
) -> GameRecord:
    game_id = stat_game_id(d)
    modern = uses_23_format(d.get("Version"))
    result_codes = RESULT_OF_AB_23 if modern else codes.RESULT_OF_AB
    pitch_fields = {**PITCH_FIELDS, "Charge Type": ("charge_type", CHARGE_TYPE_23)} if modern else PITCH_FIELDS
    contact_fields = {
        **CONTACT_FIELDS, "Contact Result - Secondary": ("secondary_result", CONTACT_SECONDARY_23),
    } if modern else CONTACT_FIELDS
    away, home = (PLAYER_ALIASES.get(d[k], d[k]) for k in ("Away Player", "Home Player"))
    raw_events = d.get("Events") or []
    if isinstance(raw_events, dict):
        raw_events = [raw_events[k] for k in sorted(raw_events, key=int)]
    raw_events = repair_stale_events(sorted(raw_events, key=lambda e: int(e["Event Num"])))

    game = {
        "game_id": game_id,
        "source": source,
        "start_ts": _epoch(d.get("Date - Start")),
        "end_ts": _epoch(d.get("Date - End")),
        "stadium": name(codes.STADIUM, d.get("StadiumID")),
        "away_player": away,
        "home_player": home,
        "away_score": int(d["Away Score"]),
        "home_score": int(d["Home Score"]),
        "innings_selected": int(d.get("Innings Selected", 0)),
        "innings_played": int(d.get("Innings Played", 0)),
        "quitter": _quitter(d.get("Quitter Team")),
        "netplay": int(bool(d.get("Netplay"))),
        "tag_set_id": tag_set_id if tag_set_id is not None else d.get("TagSetID"),
        "version": d.get("Version"),
        "my_side": "away" if me and away == me else "home" if me and home == me else None,
        "file_path": file_path,
        "n_events": len(raw_events),
    }
    rec = GameRecord(game=game)

    roster = _roster(d)
    players = {"away": away, "home": home}
    for (team, loc), entry in sorted(roster.items()):
        row = {
            "game_id": game_id, "team": team, "roster_loc": loc, "player": players[team],
            "char": name(codes.CHAR_NAME, entry.get("CharID")),
            "captain": int(bool(entry.get("Captain"))),
            "superstar": int(bool(entry.get("Superstar"))),
            "fielding_hand": name(codes.HAND, entry.get("Fielding Hand")),
            "batting_hand": name(codes.HAND, entry.get("Batting Hand")),
        }
        off, dfn = entry.get("Offensive Stats", {}), entry.get("Defensive Stats", {})
        row.update({col: int(off.get(k, 0) or 0) for k, col in OFFENSE.items()})
        row.update({col: int(dfn.get(k, 0) or 0) for k, col in DEFENSE.items()})
        rec.char_games.append(row)
        rec.char_positions += [{"game_id": game_id, "team": team, "roster_loc": loc, "char": row["char"],
                                "position": pos, "batters": n} for pos, n in positions_from(dfn).items()]

    def char_at(team: str, loc) -> str | None:
        entry = roster.get((team, int(loc))) if loc is not None else None
        return name(codes.CHAR_NAME, entry.get("CharID")) if entry else None

    final = {"away": game["away_score"], "home": game["home_score"]}
    for i, e in enumerate(raw_events):
        half = int(e["Half Inning"])
        bat, fld = ("away", "home") if half == 0 else ("home", "away")
        nxt = raw_events[i + 1] if i + 1 < len(raw_events) else None
        score_now = int(e[f"{bat.title()} Score"])
        score_next = int(nxt[f"{bat.title()} Score"]) if nxt else final[bat]
        result = name(result_codes, e.get("Result of AB"))
        batter = e.get("Runner Batter")
        contact = (e.get("Pitch") or {}).get("Contact") or {}
        # Rio occasionally records nothing at all for a play (no result, no out): the
        # next batter stepping in, same half-inning, still shows the PA ended.
        is_pa = _ended_pa(e, nxt) or bool(
            nxt and (nxt["Inning"], nxt["Half Inning"]) == (e["Inning"], e["Half Inning"])
            and int(nxt["Batter Roster Loc"]) != int(e["Batter Roster Loc"])
        )
        base_state = sum(bit for slot, bit in (("Runner 1B", 1), ("Runner 2B", 2), ("Runner 3B", 4)) if e.get(slot))
        on_base = tuple(e[slot] for slot in ("Runner 1B", "Runner 2B", "Runner 3B") if e.get(slot))
        event_num = int(e["Event Num"])

        rec.events.append({
            "game_id": game_id, "event_num": event_num, "inning": int(e["Inning"]), "half": half,
            "batting_team": bat, "outs": int(e["Outs"]), "balls": int(e["Balls"]),
            "strikes": int(e["Strikes"]), "away_score": int(e["Away Score"]),
            "home_score": int(e["Home Score"]), "away_stars": _num(e.get("Away Stars"), "i"),
            "home_stars": _num(e.get("Home Stars"), "i"), "star_chance": _num(e.get("Star Chance"), "i"),
            "pitcher_char": char_at(fld, e.get("Pitcher Roster Loc")), "pitcher_player": players[fld],
            "batter_char": char_at(bat, e.get("Batter Roster Loc")), "batter_player": players[bat],
            "catcher_char": char_at(fld, e.get("Catcher Roster Loc")),
            "pitcher_roster_loc": _num(e.get("Pitcher Roster Loc"), "i"),
            "batter_roster_loc": _num(e.get("Batter Roster Loc"), "i"),
            "pitcher_stamina": _num(e.get("Pitcher Stamina"), "i"),
            "chem_links": _num(e.get("Chemistry Links on Base"), "i"),
            "rbi": _num(e.get("RBI"), "i") or 0,
            "outs_on_play": _num(e.get("Num Outs During Play"), "i") or 0,
            "result_of_ab": result, "base_state_before": base_state,
            "runs_on_play": score_next - score_now, "pa_end": int(is_pa),
            "pa_outcome": pa_outcome(result, batter, _num(e.get("Num Outs During Play"), "i") or 0, on_base)
            if is_pa else None,
            # Rio's tracker logs a pickoff throw as an event with no pitch. The server's
            # files drop Pitch on other events too, so community events can't tell.
            "pickoff": int(not e.get("Pitch")) if source == "local" else None,
            "swing": _num((e.get("Pitch") or {}).get("Type of Swing"), codes.SWING_TYPE),
            "inferred": 0,
            **_pitch_cols(e.get("Pitch"), pitch_fields),
        })

        pitch = e.get("Pitch")
        if pitch and contact:
            row = {"game_id": game_id, "event_num": event_num}
            for key, (col, kind) in pitch_fields.items():
                row[col] = _num(pitch.get(key), kind)
            for key, (col, kind) in contact_fields.items():
                row[col] = _num(contact.get(key), kind)
            moonshot = contact.get("Star Swing Five-Star")
            if isinstance(moonshot, str) and moonshot in MOONSHOT_CODES:
                row["star_swing_five_star"] = MOONSHOT_CODES[moonshot]
            fielder = contact.get("First Fielder") or {}
            for key, (col, kind) in FIELDER_FIELDS.items():
                row[col] = _num(fielder.get(key), kind)
            if source == "community":
                _unswap_angles(row)
            rec.contacts.append(row)

        for key, slot in RUNNER_SLOTS.items():
            r = e.get(key)
            if not r:
                continue
            rec.runners.append({
                "game_id": game_id, "event_num": event_num, "slot": slot,
                "char": name(codes.CHAR_NAME, r.get("Runner Char Id")),
                "initial_base": _num(r.get("Runner Initial Base"), "i"),
                "result_base": _num(r.get("Runner Result Base"), "i"),
                "out_type": name(codes.OUT_TYPE, r.get("Out Type")),
                "out_location": _num(r.get("Out Location"), "i"),
                "steal": name(codes.STEAL, r.get("Steal")),
            })
    if source == "local":
        fill_skipped_pas(rec, raw_events)
    credit_dropped_final_pa(rec)
    return rec

# The box column behind each outcome a skipped PA can have, in the order they are tried.
SKIPPED_PA_BOX = {"HR": "homeruns", "3B": "triples", "2B": "doubles", "1B": "singles",
                  "BB": "walks_bb", "HBP": "walks_hbp", "K": "strikeouts", "SF": "sac_flys"}
SKIPPED_PA_BASE = {"1B": 1, "2B": 2, "3B": 3, "HR": 4, "BB": 1, "HBP": 1}


def fill_skipped_pas(rec: GameRecord, raw_events: list[dict]) -> int:
    """Restore a missing plate appearance when the box score confirms a skipped batter.

    A PA-ending event `a` followed in the same half by `b`, whose batter is two lineup
    spots on, leaves one batter skipped. When his box PAs (AB + BB + HBP + SF) are one
    more than his logged PAs, a stand-in goes in at a's event_num + 0.5 with `inferred`
    = 1: no pitch, the outcome his box line is one short of (else an out if the outs went
    up), the pitcher whose box batters faced is one over his logged PAs, and each runner
    moved from where a left him to where b finds him. a keeps only its own runs.
    Returns the number inserted; box numbers never change."""
    rows = {(c["team"], c["roster_loc"]): c for c in rec.char_games}
    logged_pa, logged_by, faced = {}, {}, {}
    for e in rec.events:
        if not e["pa_end"]:
            continue
        bk = (e["batting_team"], e["batter_roster_loc"])
        logged_pa[bk] = logged_pa.get(bk, 0) + 1
        by = logged_by.setdefault(bk, {})
        by[e["pa_outcome"]] = by.get(e["pa_outcome"], 0) + 1
        fk = ("home" if e["batting_team"] == "away" else "away", e["pitcher_roster_loc"])
        faced[fk] = faced.get(fk, 0) + 1

    def name_of(c):
        return name(codes.CHAR_NAME, c)

    inserts = []  # (index of a in rec.events, stand-in event, its runner rows)
    for i in range(len(rec.events) - 1):
        a, b = rec.events[i], rec.events[i + 1]
        ra, rb = raw_events[i], raw_events[i + 1]
        if not a["pa_end"] or (a["inning"], a["half"]) != (b["inning"], b["half"]):
            continue
        if b["batter_roster_loc"] is None or a["batter_roster_loc"] is None \
                or b["batter_roster_loc"] != (a["batter_roster_loc"] + 2) % 9:
            continue
        bat = a["batting_team"]
        fld = "home" if bat == "away" else "away"
        loc = (a["batter_roster_loc"] + 1) % 9
        box = rows.get((bat, loc))
        if not box:
            continue
        key = (bat, loc)
        if box["at_bats"] + box["walks_bb"] + box["walks_hbp"] + box["sac_flys"] - logged_pa.get(key, 0) != 1:
            continue
        outs, away, home, on = _after_play(ra)
        own = home if bat == "home" else away
        outs_on_play = b["outs"] - outs
        runs = (b["home_score"] if bat == "home" else b["away_score"]) - own
        if outs_on_play < 0 or runs < 0:
            continue
        # Where b finds each runner, by character (b's own batter isn't on a base yet).
        at_b = {rb[f"Runner {n}B"].get("Runner Char Id"): n for n in (1, 2, 3) if rb.get(f"Runner {n}B")}
        names_at_b = {name_of(c): n for c, n in at_b.items()}
        on_at_b = box["char"] in names_at_b
        outcome = next((o for o, col in SKIPPED_PA_BOX.items()
                        if box[col] - logged_by.get(key, {}).get(o, 0) == 1), None)
        if outcome is None and outs_on_play > 0:
            outcome = "OUT"
        if outcome is None:
            continue
        # The outcome has to fit what b finds, or nothing goes in.
        if outcome in ("1B", "2B", "3B", "BB", "HBP"):
            fits = on_at_b
        elif outcome == "HR":
            fits = runs >= 1
        else:  # K, OUT, SF
            fits = outs_on_play >= 1 or on_at_b
        if not fits:
            continue
        if a["pitcher_roster_loc"] == b["pitcher_roster_loc"]:
            ploc = a["pitcher_roster_loc"]
        else:
            over = [p for p in (a["pitcher_roster_loc"], b["pitcher_roster_loc"])
                    if (fld, p) in rows and rows[(fld, p)]["batters_faced"] - faced.get((fld, p), 0) == 1]
            if len(over) != 1:
                continue
            ploc = over[0]
        pitcher = rows.get((fld, ploc))
        if not pitcher:
            continue

        num = a["event_num"] + 0.5
        base = {"game_id": a["game_id"], "event_num": num}
        batter_char = box["char"]
        scored = 0
        if on_at_b:  # a fielder's choice or dropped third strike: b finds him on base
            batter_base = names_at_b[box["char"]]
        elif outcome == "HR":
            batter_base = 4
        elif outcome in ("K", "OUT", "SF"):
            batter_base = BATTER_OUT
        else:
            batter_base = SKIPPED_PA_BASE[outcome]
        if batter_base == 4:
            scored += 1
        runner_rows = []
        for n in sorted(on, reverse=True):
            cid = on[n]
            if cid in at_b:
                end = at_b[cid]
            elif scored < runs:
                end, scored = 4, scored + 1
            else:
                end = BATTER_OUT
            runner_rows.append({**base, "slot": f"{n}B", "char": name_of(cid), "initial_base": n,
                                "result_base": end, "out_type": "None", "out_location": None, "steal": "None"})
        runner_rows.append({**base, "slot": "batter", "char": batter_char, "initial_base": 0,
                            "result_base": batter_base, "out_type": "None", "out_location": None,
                            "steal": "None"})
        # a's runs_on_play ran to b's score, so it counted the gap's; so may its RBI.
        a["runs_on_play"] -= runs
        a["rbi"] = min(a["rbi"], a["runs_on_play"])
        standin = {
            **{c: None for c in EVENT_COLS},
            **base, "inning": a["inning"], "half": a["half"], "batting_team": bat, "outs": outs,
            "balls": 0, "strikes": 0, "away_score": away, "home_score": home,
            "away_stars": a["away_stars"], "home_stars": a["home_stars"], "star_chance": a["star_chance"],
            "chem_links": a.get("chem_links"),
            "pitcher_char": pitcher["char"], "pitcher_player": a["pitcher_player"],
            "batter_char": batter_char, "batter_player": a["batter_player"], "catcher_char": a["catcher_char"],
            "pitcher_roster_loc": ploc, "batter_roster_loc": loc,
            "rbi": runs if outcome in {*HIT_COLS, "BB", "HBP", "SF"} else 0,
            "outs_on_play": outs_on_play, "result_of_ab": None,
            "base_state_before": sum(1 << (n - 1) for n in on), "runs_on_play": runs,
            "pa_end": 1, "pa_outcome": outcome, "pickoff": 0, "inferred": 1,
        }
        inserts.append((i, standin, runner_rows))

    for i, standin, runner_rows in reversed(inserts):
        rec.events.insert(i + 1, standin)
        rec.runners += runner_rows
    if inserts:
        order = ["batter", "1B", "2B", "3B"]
        rec.runners.sort(key=lambda r: (r["event_num"], order.index(r["slot"])))
    return len(inserts)


NOT_AT_BATS = {"BB", "HBP", "SF", "SH"}
HIT_COLS = {"1B": "singles", "2B": "doubles", "3B": "triples", "HR": "homeruns"}


def credit_dropped_final_pa(rec: GameRecord) -> bool:
    """Credit a dropped final plate appearance using the event log and box score.

    - the play's out ends the game, and the fielding side's box outs are short of 3 per
      half it fielded by exactly that play's outs;
    - a walk-off (home scores, no third out), the fielding side's box runs allowed are
      short of the final score by exactly that play's runs, and the pitcher's box
      batters faced is one short of the plate appearances the events give him. The runs
      check uses the final score because the event log can contain a phantom PA.
    """
    if rec.game.get("quitter") or not rec.events:
        return False
    last = rec.events[-1]
    if not last["pa_end"] or not last["pa_outcome"]:
        return False
    bat = last["batting_team"]
    fld = "home" if bat == "away" else "away"
    outs = last["outs_on_play"]
    rows = {(c["team"], c["roster_loc"]): c for c in rec.char_games}
    pitcher = rows.get((fld, last["pitcher_roster_loc"]))
    batter = rows.get((bat, last["batter_roster_loc"]))
    if not pitcher or not batter:
        return False
    if outs and last["outs"] + outs >= 3:
        halves = {e["inning"] for e in rec.events if e["batting_team"] == bat}
        box = sum(c["outs_pitched"] for c in rec.char_games if c["team"] == fld)
        if 3 * len(halves) - box != outs:
            return False
    elif bat == "home" and last["runs_on_play"] > 0:
        allowed = sum(c["runs_allowed"] for c in rec.char_games if c["team"] == fld)
        if rec.game["home_score"] - allowed != last["runs_on_play"]:
            return False
        faced = sum(1 for e in rec.events if e["pa_end"] and e["batting_team"] == bat
                    and e["pitcher_roster_loc"] == last["pitcher_roster_loc"])
        if faced - pitcher["batters_faced"] != 1:
            return False
    else:
        return False

    o, runs = last["pa_outcome"], last["runs_on_play"]
    pitcher["batters_faced"] += 1
    pitcher["outs_pitched"] += outs
    pitcher["strikeouts_pitched"] += int(o == "K")
    pitcher["was_pitcher"] = 1
    batter["at_bats"] += int(o not in NOT_AT_BATS)
    batter["strikeouts"] += int(o == "K")
    if o in HIT_COLS:
        batter["hits"] += 1
        batter[HIT_COLS[o]] += 1
        pitcher["hits_allowed"] += 1
        pitcher["hrs_allowed"] += int(o == "HR")
    batter["walks_bb"] += int(o == "BB")
    batter["walks_hbp"] += int(o == "HBP")
    pitcher["batters_walked"] += int(o == "BB")
    pitcher["batters_hit"] += int(o == "HBP")
    if runs:
        # Runs on a hit, walk or sacrifice are driven in; the box can't say whether a
        # runner who reached on an error scored, so they count as earned.
        batter["rbi"] += runs if o in {*HIT_COLS, "BB", "HBP", "SF", "SH"} else 0
        pitcher["runs_allowed"] += runs
        pitcher["earned_runs"] += runs
    return True


def _unswap_angles(row: dict) -> None:
    """The Project Rio server stores vertical and horizontal angles swapped: in its
    files "Vert Angle" tracks spray direction and "Horiz Angle" tracks launch height,
    while the files Rio writes locally have them the right way round."""
    row["vert_angle"], row["horiz_angle"] = row["horiz_angle"], row["vert_angle"]


# /landing_data/ field -> (contacts column, kind)
LANDING_FIELDS = {
    "pitch_type": ("pitch_type", codes.PITCH_TYPE),
    "charge_pitch_type": ("charge_type", codes.CHARGE_TYPE),
    "type_of_swing": ("swing_type", codes.SWING_TYPE),
    "type_of_contact": ("contact_type", codes.CONTACT_TYPE),
    "charge_power_up": ("charge_power_up", "f"),
    "charge_power_down": ("charge_power_down", "f"),
    "frame_of_swing": ("frame_of_swing", "f"),
    "ball_power": ("ball_power", "f"),
    "ball_vert_angle": ("horiz_angle", "f"),  # swapped by the server: see _unswap_angles
    "ball_horiz_angle": ("vert_angle", "f"),
    "contact_absolute": ("contact_absolute", "f"),
    "contact_quality": ("contact_quality", "f"),
    "ball_x_velocity": ("velocity_x", "f"),
    "ball_y_velocity": ("velocity_y", "f"),
    "ball_z_velocity": ("velocity_z", "f"),
    "ball_x_landing_pos": ("landing_x", "f"),
    "ball_y_landing_pos": ("landing_y", "f"),
    "ball_z_landing_pos": ("landing_z", "f"),
    "ball_max_height": ("max_height", "f"),
    "ball_hang_time": ("hang_time", "f"),
    "final_result": ("secondary_result", codes.RESULT_OF_AB),
    "fielder_position": ("fielder_pos", codes.FIELDER_POSITION),
    "fielder_char_id": ("fielder_char", codes.CHAR_NAME),
    "fielder_jump": ("fielder_jump", "i"),
    "fielder_x_pos": ("fielder_x", "f"),
    "fielder_z_pos": ("fielder_z", "f"),
    "bat_x_contact_pos": ("bat_x", "f"),
    "bat_z_contact_pos": ("bat_z", "f"),
}


def contact_from_landing(row: dict, version: str | None = None) -> dict:
    """Map one /landing_data/ row to a contacts row (same columns as stat-file contacts)."""
    out = {c: None for c in CONTACT_COLS}
    out["game_id"], out["event_num"] = int(row["game_id"]), int(row["event_num"])
    fields = {
        **LANDING_FIELDS,
        "charge_pitch_type": ("charge_type", CHARGE_TYPE_23),
        "final_result": ("secondary_result", RESULT_OF_AB_23),
    } if uses_23_format(version) else LANDING_FIELDS
    for key, (col, kind) in fields.items():
        out[col] = _num(row.get(key), kind)
    return out
