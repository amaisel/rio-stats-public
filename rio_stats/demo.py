"""Generate a fictional season and a separate synthetic reference pool."""

import math
from contextlib import closing
from pathlib import Path
from random import Random

from .baselines import BaselineSet, compute_baselines, save
from .config import Settings
from .db import connect, write_game
from .parse import parse_game

DEMO_TEAM = "Demo Team"
OPPONENTS = ("CPU", "Practice Squad")
ROSTERS = (
    ("Mario", "Luigi", "Yoshi", "Birdo", "Peach", "Daisy", "Toad(R)", "Toadette", "Boo"),
    ("Bowser", "Bowser Jr", "Wario", "Waluigi", "DK", "Diddy", "Dixie", "Goomba", "King Boo"),
)
POSITIONS = ("P", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
STADIUMS = ("Mario Stadium", "Peach Garden", "Yoshi Park", "DK Jungle")
CONTACT_TYPES = ("Sour - Left", "Nice - Left", "Perfect", "Nice - Right", "Sour - Right")
HITS = {"Single": 1, "Double": 2, "Triple": 3, "HR": 4}
HIT_STATS = ("Singles", "Doubles", "Triples", "Homeruns")


def _pitch(rng: Random, *, swing: str) -> dict:
    kind = rng.choices(("Curve", "Charge", "ChangeUp"), weights=(5, 3, 2))[0]
    speed = {"Curve": 78, "Charge": 94, "ChangeUp": 66}[kind]
    return {
        "Pitch Type": kind, "Charge Type": "Perfect" if kind == "Charge" else "N/A",
        "Pitch Speed": speed + rng.uniform(-4, 4), "In Strikezone": int(rng.random() < 0.8),
        "Type of Swing": swing,
    }


def _contact(rng: Random, fielding: tuple[str, ...], park: int) -> tuple[str, dict]:
    quality = rng.random()
    contact_type = CONTACT_TYPES[min(4, int(quality * 5))]
    power = rng.uniform(15, 85) + (30 if contact_type == "Perfect" else 0)
    angle = rng.uniform(-12, 52)
    spray = rng.uniform(-42, 42)
    height = max(0.4, power * max(0, math.sin(math.radians(angle))) / 4)
    distance = max(7, power * 0.8 + min(22, angle * 0.6) + rng.uniform(-9, 9))
    fence = 84 + park * 3 - abs(spray) / 6
    if distance >= fence and angle >= 16:
        result = "HR"
    elif rng.random() < 0.20 + (0.28 if 3 < angle < 30 else 0) + power / 500:
        result = rng.choices(("Single", "Double", "Triple"), weights=(75, max(5, distance - 42), 2))[0]
    else:
        result = "Out" if angle < 10 else "Caught"
    x, z = distance * math.sin(math.radians(spray)), distance * math.cos(math.radians(spray))
    pos = (5 if spray < 0 else 3) if distance < 45 else (6 if spray < -15 else 8 if spray > 15 else 7)
    contact = {
        "Type of Contact": contact_type, "Contact Quality": quality, "Ball Power": power,
        "Vert Angle": (angle * 4096 / 360) % 4096, "Horiz Angle": (spray * 4096 / 360) % 4096,
        "Ball Landing Position - X": x, "Ball Landing Position - Y": 0,
        "Ball Landing Position - Z": z, "Ball Max Height": height,
        "Ball Hang Time": 24 + height * 5,
        "Contact Result - Primary": "Out" if result in {"Out", "Caught"} else "Fair",
        "Contact Result - Secondary": {"Out": "Out-force", "Caught": "Out-caught"}.get(result, result),
    }
    if result != "HR":
        contact["First Fielder"] = {
            "Fielder Position": POSITIONS[pos], "Fielder Character": fielding[pos],
            "Fielder Position - X": x, "Fielder Position - Z": z, "Fielder Bobble": "None",
        }
    return result, contact


def _increment(stats: dict, key: str, amount: int = 1) -> None:
    stats[key] = stats.get(key, 0) + amount


def _runner(char: str, start: int, end: int, out: str = "None") -> dict:
    return {"Runner Char Id": char, "Runner Initial Base": start, "Runner Result Base": end, "Out Type": out}


def make_game(game_id: int, rng: Random) -> dict:
    """Make a decoded stat file from simulated pitches and consistent box totals."""
    park = game_id % len(STADIUMS)
    demo_side = game_id % 2
    players = [OPPONENTS[(game_id // 2) % 2]] * 2
    players[demo_side] = DEMO_TEAM
    chars = ROSTERS if demo_side == 0 else ROSTERS[::-1]
    lineups = [
        [{"CharID": char, "Captain": slot == 0, "Batting Hand": "Right", "Offensive Stats": {},
          "Defensive Stats": {"Batters Per Position": [{POSITIONS[slot]: 0}]}}
         for slot, char in enumerate(lineup)]
        for lineup in chars
    ]
    events, scores, turns = [], [0, 0], [0, 0]
    innings = 5
    inning = 1
    while True:
        for bat in (0, 1):
            field = 1 - bat
            if bat == 1 and inning >= innings and scores[1] > scores[0]:
                break
            pitcher = lineups[field][0]["Defensive Stats"]
            bases, outs = {}, 0

            while outs < 3:
                slot = turns[bat] % 9
                batter = chars[bat][slot]
                offense = lineups[bat][slot]["Offensive Stats"]
                event = {
                    "Inning": inning, "Half Inning": bat, "Outs": outs,
                    "Away Score": scores[0], "Home Score": scores[1],
                    "Pitcher Roster Loc": 0, "Catcher Roster Loc": 1, "Batter Roster Loc": slot,
                }
                for base, char in bases.items():
                    event[f"Runner {base}B"] = _runner(char, base, base)
                is_k = rng.random() < 0.17
                strikes = 2 if is_k else rng.randrange(3)
                for strike in range(strikes):
                    events.append({**event, "Event Num": len(events), "Balls": 0, "Strikes": strike,
                                   "Result of AB": "None", "Pitch": _pitch(rng, swing="Slap")})

                pitch = _pitch(rng, swing=rng.choice(("Slap", "Slap", "Charge")))
                if is_k:
                    result = "Strikeout"
                else:
                    result, contact = _contact(rng, chars[field], park)
                    pitch["Contact"] = contact

                hit = HITS.get(result, 0)
                if hit:
                    moves = {base: (char, min(4, base + hit)) for base, char in bases.items()}
                    event.update({f"Runner {base}B": _runner(char, base, end) for base, (char, end) in moves.items()})
                    runs = sum(end == 4 for _, end in moves.values()) + (hit == 4)
                    bases = {end: char for char, end in moves.values() if end < 4}
                    if hit < 4:
                        bases[hit] = batter
                    event["Runner Batter"] = _runner(batter, 0, hit)
                    scores[bat] += runs
                    _increment(offense, "Hits")
                    _increment(offense, HIT_STATS[hit - 1])
                    _increment(offense, "RBI", runs)
                    _increment(pitcher, "Hits Allowed")
                    _increment(pitcher, "HRs Allowed", int(hit == 4))
                    _increment(pitcher, "Runs Allowed", runs)
                    _increment(pitcher, "Earned Runs", runs)
                else:
                    out_type = {"Strikeout": "Strike-out", "Caught": "Caught", "Out": "Force"}[result]
                    event["Runner Batter"] = _runner(batter, 0, 255, out_type)
                    outs += 1
                    _increment(pitcher, "Outs Pitched")
                    if is_k:
                        _increment(offense, "Strikeouts")
                        _increment(pitcher, "Strikeouts")

                events.append({**event, "Event Num": len(events), "Balls": 0, "Strikes": strikes, "Pitch": pitch,
                               "Result of AB": result, "Num Outs During Play": int(not hit),
                               "RBI": runs if hit else 0})
                turns[bat] += 1
                _increment(offense, "At Bats")
                _increment(pitcher, "Batters Faced")
                _increment(pitcher, "Pitches Thrown", strikes + 1)
                pitcher["Was Pitcher"] = 1
                for fielder, position in zip(lineups[field], POSITIONS):
                    fielder["Defensive Stats"]["Batters Per Position"][0][position] += 1
                if bat == 1 and inning >= innings and scores[1] > scores[0]:
                    break
        if inning >= innings and scores[0] != scores[1]:
            break
        inning += 1

    start = 946684800 + game_id * 43200  # Fixed fictional schedule beginning January 2000.
    return {
        "GameID": game_id, "Date - Start": start, "Date - End": start + 1200,
        "Away Player": players[0], "Home Player": players[1],
        "Away Score": scores[0], "Home Score": scores[1], "StadiumID": STADIUMS[park],
        "Innings Selected": innings, "Innings Played": inning, "TagSetID": 79,
        "Character Game Stats": {
            f"{side} Roster {slot}": entry
            for side, lineup in zip(("Away", "Home"), lineups) for slot, entry in enumerate(lineup)
        },
        "Events": events,
    }


def prepare_demo(directory: Path) -> Settings:
    """Build the demo exclusively from generated data in the supplied directory."""
    settings = Settings(directory, DEMO_TEAM, directory, 8765, "", directory)
    rng = Random(3401)
    with closing(connect(settings.local_db)) as season:
        for game_id in range(1, 17):
            write_game(season, parse_game(make_game(game_id, rng), source="local", me=DEMO_TEAM))

    with closing(connect(Path(":memory:"))) as reference:
        for game_id in range(1001, 1161):
            game = parse_game(make_game(game_id, rng), source="local", me=None)
            # The generated telemetry already uses the decoded angle convention.
            game.game["source"] = "community"
            write_game(reference, game)
        model = compute_baselines([reference], tag_set=None)
    model.pool["label"] = "simulated reference games"
    model.weights.source = "simulated reference games"
    save(BaselineSet(pools={"all": model}), settings.baselines_path)
    return settings
