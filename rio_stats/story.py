"""Game stories, feats and record candidates, built from one game-detail dict
(queries.game_detail). Pure functions, no database.

- `game_story`: the recap's headline and notes, three stars by WPA, excitement
  (summed win-probability swings), lead changes, the turning point, the longest and
  hardest-hit balls, the game's feats, its surprises (plays the odds called out, from
  each play's `odds`, ranked by how unlikely they were times how much they mattered),
  luck (hits against expected hits, with the spread chance alone gives them) and the
  key moments worth rewatching.
- `game_feats`: milestones each team reached (cycle, grand slam, walk-off, shutout,
  struck out the side, ...). Keys are in ACHIEVEMENTS.
- `record_entries`: the values the records book ranks (RECORDS), for both teams.
"""

import math

from .fielding import FIELDING_NOTE_RUNS
from .odds import CALL_P, LONG_SHOT_RATE, LUCK_Z, LUCKY_BREAK_P, MIN_CELL_N, OUTS_IN_PLAY, ROBBERY_XBA

SIDES = ("away", "home")
HITS = {"1B", "2B", "3B", "HR"}
REACHED = HITS | {"BB", "HBP", "ROE", "FC"}
NOUN = {"1B": "single", "2B": "double", "3B": "triple", "HR": "homer", "BB": "walk", "HBP": "hit-by-pitch",
        "SF": "sacrifice fly", "SH": "sacrifice bunt", "ROE": "error", "FC": "fielder's choice",
        "K": "strikeout", "OUT": "out"}
NUMBER = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}

COMEBACK_RUNS = 3
BLOWOUT_RUNS = 7
MERCY_RUNS = 10
CLUTCH_WPA = 0.3
BIG_INNING_RUNS = 5
DUEL_RUNS_PER_INNING = 0.6  # both teams' runs per inning played: 3 in a 5-inning game
SLUGFEST_RUNS_PER_INNING = 3.0  # 15 in 5
SURPRISE_TOP = 5
MOMENT_SWINGS = 4  # biggest swings among the key moments
MOMENT_SWING = 0.08  # ...if they moved win probability at least this much
MOMENT_SURPRISES = 3  # top-ranked surprises among the key moments...
MOMENT_STAKES = 0.03  # ...if the other way would have left the game this far from where it went
NOTE_STAKES = 0.05  # a surprise worth a note in the recap

# Achievements: (name, description, kind). Kind "dubious" is a team's own misfortune.
ACHIEVEMENTS = {
    "cycle": ("Hit for the cycle", "A single, double, triple and home run in one game", "batting"),
    "multi_hr": ("Multi-homer game", "Two or more home runs in one game", "batting"),
    "three_hr": ("Three-homer game", "Three home runs in one game", "batting"),
    "four_hit": ("Four-hit game", "Four or more hits in one game", "batting"),
    "five_rbi": ("Five-RBI game", "Drove in five or more runs in one game", "batting"),
    "grand_slam": ("Grand slam", "A home run with the bases loaded", "batting"),
    "star_hr": ("Star-swing homer", "A home run on a star swing", "batting"),
    "back_to_back": ("Back-to-back homers", "Home runs by consecutive batters", "batting"),
    "walk_off": ("Walk-off", "Ended the game with the winning run", "batting"),
    "walk_off_hr": ("Walk-off homer", "Ended the game with a home run", "batting"),
    "clutch": ("Clutch hit", "One plate appearance worth +30% win probability", "batting"),
    "lucky_break": ("Lucky break", ("A hit on a ball that goes for that many bases one time in "
                                   f"{round(1 / LUCKY_BREAK_P)} or less"), "batting"),
    "long_shot": ("Long shot", f"A 1-in-{round(1 / CALL_P)} homer by a character who goes deep once in "
                  f"{round(1 / LONG_SHOT_RATE)}+ trips", "batting"),
    "big_inning": ("Big inning", "Five or more runs in one half-inning", "team"),
    "comeback": ("Comeback win", "Won after trailing by three or more runs", "team"),
    "blowout": ("Blowout", "Won by seven or more runs", "team"),
    "extra_win": ("Extra-inning win", "Won a game that went past its scheduled innings", "team"),
    "k_side": ("Struck out the side", "All three outs of an inning by strikeout", "pitching"),
    "immaculate": ("Immaculate inning", "Three strikeouts on nine pitches", "pitching"),
    "seven_k": ("Strikeout artist", "Seven or more strikeouts by one pitcher", "pitching"),
    "complete_game": ("Complete game", "One pitcher got every out", "pitching"),
    "robbery": ("Highway robbery",
                f"Retired a batter on a ball that's a hit {round(ROBBERY_XBA * 100)}% of the time or more", "pitching"),
    "shutout": ("Shutout", "Held the other team scoreless", "pitching"),
    "no_hitter": ("No-hitter", "Held the other team without a hit", "pitching"),
    "perfect_game": ("Perfect game", "Nobody reached base", "pitching"),
    "hat_trick": ("Hat trick", "Struck out three times in one game", "dubious"),
    "blown_lead": ("Blown lead", "Lost after leading by three or more runs", "dubious"),
    "mercy": ("Mercy-ruled", "Lost by ten or more before the last inning", "dubious"),
}

# Records: (name, scope, format, better). Scope: team (a game), char (one character's
# game), play (one plate appearance). Format tells the dashboard how to print values.
RECORDS = {
    "runs": ("Most runs in a game", "team", "int", "high"),
    "margin": ("Biggest win", "team", "int", "high"),
    "comeback_wp": ("Biggest comeback", "team", "comeback", "low"),  # the winner's lowest WP
    "excitement": ("Most exciting game", "team", "dec", "high"),
    "inning_runs": ("Most runs in an inning", "team", "int", "high"),
    "team_hits": ("Most hits in a game", "team", "int", "high"),
    "team_hr": ("Most homers in a game", "team", "int", "high"),
    "char_hits": ("Most hits by a character", "char", "int", "high"),
    "char_hr": ("Most homers by a character", "char", "int", "high"),
    "char_rbi": ("Most RBI by a character", "char", "int", "high"),
    "char_k": ("Most strikeouts by a pitcher", "char", "int", "high"),
    "char_wpa": ("Best single-game WPA", "char", "wpa", "high"),
    "longest_hr": ("Longest home run", "play", "dist", "high"),
    "hardest_hit": ("Hardest-hit ball", "play", "int", "high"),
    "highest": ("Highest fly ball", "play", "dist", "high"),
    "biggest_play": ("Biggest single play", "play", "wpa", "high"),
    "unlikeliest_hit": ("Unlikeliest hit", "play", "odds", "low"),
    "robbery": ("Biggest robbery", "play", "pct", "high"),
    # Across games; career.py keeps these.
    "win_streak": ("Longest winning streak", "streak", "int", "high"),
    "hit_streak": ("Longest hitting streak", "streak", "int", "high"),
}

# Floors on the adjusted excitement, highest first. A label's level is its place from the bottom (0-4).
# Set from your first 35 games so about 1 in 7 is a classic and 1 in 5 a thriller (the old 3.0 / 2.2
# floors made 21 of 34 one or the other).
EXCITEMENT_LABELS = ((4.0, "Instant classic"), (3.0, "Thriller"), (2.0, "Back and forth"), (1.4, "Solid"),
                     (0.0, "Laugher"))
# A game won by this many runs or more is at most "Solid", however much it swung early: a 13-6 game
# isn't a thriller to anyone who saw the end.
EXCITEMENT_ROUT_MARGIN = 5
EXCITEMENT_ROUT_LEVEL = 1
EXCITEMENT_REF_INNINGS = 5  # excitement is adjusted to a game this long


def other(team: str) -> str:
    return "home" if team == "away" else "away"


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def ip(outs: int) -> str:
    return f"{outs // 3}.{outs % 3}"


def article(phrase: str) -> str:
    return "an" if phrase[:1].lower() in "aeiou" or phrase.startswith("RBI") else "a"


def play_phrase(p: dict) -> str:
    """"two-run double", "solo homer", "grand slam", "RBI single", "RBI groundout"."""
    if p.get("kind") == "baserunning":
        return p["text"]  # "Mario stole home"
    o, runs = p["outcome"], p["runs"] or 0
    noun = NOUN.get(o, o)
    if o == "OUT" and (p.get("how") or {}).get("label"):
        noun = p["how"]["label"].lower()  # "RBI groundout", "two-run flyout"
        if noun in ("double play", "triple play"):
            return noun  # no RBI on a double play
    if o == "HR":
        # Count the runners, not the runs: Rio can fold a later run into the play.
        if p.get("before"):
            runs = bin(p["before"]["bases"]).count("1") + 1
        return "grand slam" if runs >= 4 else "solo homer" if runs <= 1 else f"{NUMBER[runs]}-run homer"
    if not runs:
        return noun
    if o == "SH" or (o in ("1B", "FC") and (p.get("how") or {}).get("bunt")):
        return "squeeze bunt"  # a run scored on a bunt, the batter out or safe
    if o in ("BB", "HBP"):
        return f"bases-loaded {noun}"
    if o in ("1B", "2B", "3B", "SF", "FC", "OUT", "ROE"):
        return f"RBI {noun}" if runs == 1 else f"{NUMBER.get(runs, runs)}-run {noun}"
    return noun


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def _credit(p: dict, team: str) -> float:
    """A play's win probability added for `team`."""
    return p["wpa_home"] if team == "home" else -p["wpa_home"]


def _finished(g: dict) -> bool:
    return not g["quitter"]


def _winner(g: dict) -> str | None:
    if g["away_score"] == g["home_score"]:
        return None
    return "away" if g["away_score"] > g["home_score"] else "home"


def _pitchers(d: dict, team: str) -> list[dict]:
    return [e for e in d["box"][team] if e.get("pitching") and e["pitching"]["outs"] > 0]


def _box_entry(d: dict, team: str, char: str) -> dict | None:
    return next((e for e in d["box"][team] if e["char"] == char), None)


def walk_off(d: dict) -> dict | None:
    """The play that won it in the home team's last half, if it did: the last PA, or a
    baserunning row after it (a steal of home)."""
    g, plays = d["game"], d["plays"]
    if g["quitter"] or g["home_score"] <= g["away_score"] or not plays:
        return None
    last = plays[-1]
    running = d.get("baserunning") or []
    if running and running[-1]["event_num"] > last["event_num"]:
        last = running[-1]
    a, h = last["before"]["score"]
    a2, h2 = last["after"]["score"]
    return last if last["half"] == 1 and h <= a and h2 > a2 else None


def score_swings(d: dict) -> dict:
    """Lead changes, ties, and each team's biggest deficit and lead (with when it happened)."""
    leader, changes, ties = None, 0, 0
    worst = {t: {"runs": 0, "inning": None, "half": None} for t in SIDES}  # biggest deficit
    best = {t: 0 for t in SIDES}  # biggest lead
    was_tied = True
    for p in d["plays"]:
        for state in (p["before"], p["after"]):
            a, h = state["score"]
            for t, diff in (("away", h - a), ("home", a - h)):
                if diff > worst[t]["runs"]:
                    worst[t] = {"runs": diff, "inning": p["inning"], "half": p["half"]}
                best[t] = max(best[t], -diff)
        a, h = p["after"]["score"]
        now = "away" if a > h else "home" if h > a else None
        if now and leader and now != leader:
            changes += 1
        if now is None and not was_tied:
            ties += 1
        was_tied = now is None
        leader = now or leader
    return {"lead_changes": changes, "ties": ties, "max_deficit": worst, "max_lead": best}


def lowest_wp(d: dict, team: str) -> float | None:
    """The lowest win probability `team` had before the final out."""
    series = [w["home_wp"] for w in d["wp"] if w["event_num"] is not None]
    if not series:
        return None
    return min(series) if team == "home" else min(1 - w for w in series)


def excitement(d: dict) -> dict:
    """Summed absolute win-probability swings over every pitch (a game excitement index).
    Longer games add up more swings, so `adjusted` scales `value` to a game of
    EXCITEMENT_REF_INNINGS (swings grow about with the square root of the length).
    The label and its `level` (0 = lowest) come from the adjusted value, capped at
    EXCITEMENT_ROUT_LEVEL for a game won by EXCITEMENT_ROUT_MARGIN runs or more."""
    wp = [w["home_wp"] for w in d["wp"]]
    value = sum(abs(b - a) for a, b in zip(wp, wp[1:]))
    g = d["game"]
    adjusted = value * math.sqrt(EXCITEMENT_REF_INNINGS / max(g["innings_played"], 1))
    i = next(i for i, (floor, _) in enumerate(EXCITEMENT_LABELS) if adjusted >= floor)
    if abs(g["away_score"] - g["home_score"]) >= EXCITEMENT_ROUT_MARGIN:
        i = max(i, len(EXCITEMENT_LABELS) - 1 - EXCITEMENT_ROUT_LEVEL)
    return {"value": round(value, 3), "adjusted": round(adjusted, 3), "label": EXCITEMENT_LABELS[i][1],
            "level": len(EXCITEMENT_LABELS) - 1 - i}


def _bat_line(e: dict) -> str | None:
    b = e["batting"]
    if not b["PA"]:
        return None
    parts = [f"{b['H']}-for-{b['AB']}"]
    for key in ("HR", "3B", "2B"):
        if b[key]:
            parts.append(key if b[key] == 1 else f"{b[key]} {key}")
    if e.get("rbi"):
        parts.append(f"{e['rbi']} RBI")
    walks = b["BB"] + b["HBP"]
    if walks:
        parts.append("BB" if walks == 1 else f"{walks} BB")
    return ", ".join(parts)


def _pit_line(e: dict) -> str | None:
    p = e.get("pitching")
    if not p or not p["outs"]:
        return None
    return f"{ip(p['outs'])} IP, {p['H']} H, {p['ER']} ER, {p['K']} K"


STAR_KINDS = {"batters": "batting", "pitchers": "pitching", "baserunners": "baserunning"}


def three_stars(d: dict) -> list[dict]:
    """Top three by WPA (batting, pitching and baserunning), either team, with their stat lines."""
    total: dict[tuple[str, str], dict] = {}
    for kind, field in STAR_KINDS.items():
        for r in d["wpa_leaders"].get(kind, []):
            t = total.setdefault((r["char"], r["team"]), {"char": r["char"], "team": r["team"],
                                                          "batting": 0.0, "pitching": 0.0, "baserunning": 0.0})
            t[field] += r["wpa"]
    stars = sorted(total.values(), key=lambda s: s["batting"] + s["pitching"] + s["baserunning"], reverse=True)[:3]
    out = []
    for s in stars:
        e = _box_entry(d, s["team"], s["char"])
        lines = [(abs(s["batting"]), _bat_line(e) if e else None), (abs(s["pitching"]), _pit_line(e) if e else None)]
        lines = [text for _, text in sorted(lines, key=lambda x: -x[0]) if text]
        out.append({**s, "wpa": round(s["batting"] + s["pitching"] + s["baserunning"], 4), "lines": lines})
    return out


def _ball(c: dict) -> dict:
    return {"char": c["batter_char"], "team": c["batting_team"], "outcome": c["pa_outcome"],
            "distance": c["distance"], "power": c["ball_power"], "height": c["max_height"],
            "inning": c["inning"], "half": c["half"], "event_num": c["event_num"]}


def _longest_hit(d: dict, team: str | None = None) -> dict | None:
    hits = [c for c in d["contacts"] if c["pa_outcome"] in HITS and c["distance"] is not None
            and team in (None, c["batting_team"])]
    return _ball(max(hits, key=lambda c: c["distance"])) if hits else None


def _hardest_hit(d: dict, team: str | None = None) -> dict | None:
    balls = [c for c in d["contacts"] if c["ball_power"] is not None and team in (None, c["batting_team"])]
    return _ball(max(balls, key=lambda c: c["ball_power"])) if balls else None


def _batter_drove_it(p: dict) -> bool:
    """False for a baserunning row, and when runs on a strikeout came from running (Rio
    folds a steal or a throwing error on the pitch into the strikeout)."""
    return p.get("kind") != "baserunning" and p["outcome"] != "K"


def _turning_point(d: dict, team: str) -> dict | None:
    """`team`'s biggest plate appearance at the plate."""
    plays = [p for p in d["plays"] if p["batting_team"] == team and _batter_drove_it(p)]
    best = max(plays, key=lambda p: _credit(p, team), default=None)
    return best if best and _credit(best, team) > 0 else None


def _play_ref(p: dict, team: str) -> dict:
    return {"event_num": p["event_num"], "inning": p["inning"], "half": p["half"], "batter": p["batter"],
            "pitcher": p["pitcher"], "outcome": p["outcome"], "runs": p["runs"], "phrase": play_phrase(p),
            "wpa": round(_credit(p, team), 4)}


def _odds(p: dict) -> dict:
    return p.get("odds") or {}


def _callout(p: dict, kind: str) -> dict | None:
    return next((c for c in _odds(p).get("callouts", []) if c["kind"] == kind), None)


def luck_verdict(diff: float, sd: float) -> tuple[float | None, str | None]:
    """`z`: `diff` hits in units of chance's spread `sd`, less half a hit since hits come
    whole (a continuity correction: one bloop alone isn't a streak of luck). `verdict` is
    lucky or unlucky only at LUCK_Z or more; anything inside that is the normal range."""
    z = math.copysign(max(0.0, abs(diff) - 0.5), diff) / sd if sd > 0 else None
    return z, None if z is None or abs(z) < LUCK_Z else "lucky" if z > 0 else "unlucky"


def luck(d: dict) -> dict:
    """Hits against expected hits (summed xBA) on balls in play from trusted cells, for
    each team and batter.

    Each ball is a coin flip at its own xBA, so chance alone spreads the hit total by
    `sd` = sqrt(sum xBA (1 - xBA)), about two hits a game for a team. `z` and `verdict`
    are from luck_verdict.
    """
    teams = {t: {"balls": 0, "hits": 0, "xh": 0.0, "var": 0.0} for t in SIDES}
    batters: dict[tuple[str, str], dict] = {}
    for p in d["plays"]:
        o = _odds(p)
        xba = o.get("xba")
        if xba is None or o.get("cell_n", 0) < MIN_CELL_N:
            continue
        team = p["batting_team"]
        b = batters.setdefault((p["batter"], team), {"char": p["batter"], "team": team, "balls": 0, "hits": 0,
                                                    "xh": 0.0, "var": 0.0})
        for row in (teams[team], b):
            row["balls"] += 1
            row["hits"] += p["outcome"] in HITS
            row["xh"] += xba
            row["var"] += xba * (1 - xba)
    for row in [*teams.values(), *batters.values()]:
        diff, sd = row["hits"] - row["xh"], math.sqrt(row.pop("var"))
        z, verdict = luck_verdict(diff, sd)
        row.update(diff=diff, sd=sd, z=z, verdict=verdict)
    return {"teams": teams, "batters": sorted(batters.values(), key=lambda r: r["diff"], reverse=True)}


def surprises(d: dict, top: int = SURPRISE_TOP) -> list[dict]:
    """The plays the odds called out, ranked by odds.score: how unlikely each was times
    how much it mattered (-ln p times how far apart the play and its what-if leave the
    game), so a robbery in a blowout ranks below a bloop that tied it. Ties go to the
    less likely play."""
    out = []
    for p in d["plays"]:
        o = _odds(p)
        if not o.get("kind"):
            continue
        team, alt = p["batting_team"], o.get("alt")
        before = p["before"]["home_wp"]
        sign = 1 if team == "home" else -1
        out.append({**_play_ref(p, team), "team": team, "kind": o["kind"], "label": o["label"], "why": o["why"],
                    "p": o["p"], "xba": o.get("xba"), "stakes": o.get("stakes") or 0.0, "score": o.get("score") or 0.0,
                    "x_wpa": None if o.get("x_wpa_home") is None else sign * o["x_wpa_home"],
                    "alt": alt and {**alt, "wpa": sign * (alt["home_wp"] - before)}})
    return sorted(out, key=lambda s: (-s["score"], s["p"]))[:top]


def _moment_title(p: dict, surprise: dict | None, walked_off: bool) -> str:
    if p.get("kind") == "baserunning":
        return p["text"]
    if walked_off and _batter_drove_it(p):
        return f"{p['batter']} walks it off"
    if surprise:
        kind = surprise["kind"]
        if kind == "robbed":
            return f"{p['batter']} robbed"
        if kind == "long_shot":
            return f"{p['batter']}'s long-shot homer"
        if kind == "fooled":
            return f"{p['pitcher']} fools {p['batter']}"
        return f"{p['batter']}'s {_lucky_phrase(p)}"
    if p["outcome"] == "K" and not p["runs"]:
        return f"{p['pitcher']} strikes out {p['batter']}"
    if p["outcome"] in ("OUT", "FC") and not p["runs"]:
        return f"{p['pitcher']} gets {p['batter']}"
    return f"{p['batter']}'s {play_phrase(p)}"


def moments(d: dict, surp: list[dict]) -> list[dict]:
    """The plays worth rewatching, in order: the biggest swings, the top-ranked surprises
    that mattered and the walk-off. `kinds` says why each made the cut."""
    picks: dict[int, dict] = {}
    by_ev = {p["event_num"]: p for p in d["plays"]}
    by_surprise = {s["event_num"]: s for s in surp}
    wo = walk_off(d)

    def add(p: dict, kind: str):
        m = picks.get(p["event_num"])
        if m is None:
            s = by_surprise.get(p["event_num"])
            m = picks[p["event_num"]] = {
                **_play_ref(p, p["batting_team"]), "team": p["batting_team"], "kinds": [], "wpa_home": p["wpa_home"],
                "title": _moment_title(p, s, p is wo),
                "label": s["label"] if s else None, "p": s["p"] if s else None}
        if kind not in m["kinds"]:
            m["kinds"].append(kind)

    for p in sorted(d["plays"], key=lambda p: abs(p["wpa_home"]), reverse=True)[:MOMENT_SWINGS]:
        if abs(p["wpa_home"]) >= MOMENT_SWING:
            add(p, "swing")
    for s in [s for s in surp if s["stakes"] >= MOMENT_STAKES][:MOMENT_SURPRISES]:
        add(by_ev[s["event_num"]], s["kind"])
    if wo:
        add(wo, "walk_off")
    return sorted(picks.values(), key=lambda m: m["event_num"])


def _luck_word(p: dict) -> str | None:
    """"bloop", "seeing-eye", "lucky" or "long-shot" for a hit the odds were against."""
    o = _odds(p)
    if o.get("kind") == "lucky":
        return o.get("style") or "lucky"
    return "long-shot" if o.get("kind") == "long_shot" else None


def _lucky_phrase(p: dict) -> str:
    """play_phrase with the luck it took: "bloop RBI single", "lucky two-run homer"."""
    phrase, word = play_phrase(p), _luck_word(p)
    if not word:
        return phrase
    if word in ("bloop", "seeing-eye"):
        return phrase.replace("single", f"{word} single") if phrase.startswith("RBI") else f"{word} {phrase}"
    return f"{word} {phrase}"


def _hero_phrase(e: dict) -> str | None:
    b = e["batting"]
    if b["HR"] >= 2:
        return f"{NUMBER.get(b['HR'], b['HR'])} homers"
    if (e.get("rbi") or 0) >= 3:
        return f"{e['rbi']}-RBI day"
    if b["H"] >= 3:
        return f"{b['H']}-hit day"
    return None


def _headline(d: dict, swings: dict, feats: list[dict]) -> str:
    g = d["game"]
    names = {t: d["linescore"][t]["player"] for t in SIDES}
    w = _winner(g)
    if g["quitter"]:
        q = g["quitter"]
        qs, os_ = g[f"{q}_score"], g[f"{other(q)}_score"]
        state = (f"down {os_}–{qs}" if qs < os_ else f"up {qs}–{os_}" if qs > os_ else f"tied {qs}–{os_}")
        return f"{names[q]} quits in the {ordinal(g['innings_played'])}, {state} on {names[other(q)]}"
    if w is None:
        return f"{names['away']} and {names['home']} play to a {g['away_score']}–{g['home_score']} tie"
    l = other(w)
    ws, ls = g[f"{w}_score"], g[f"{l}_score"]
    score = f"{ws}–{ls}"
    W, L = names[w], names[l]
    keys = {f["key"] for f in feats if f["team"] == w}
    pitchers = [e["char"] for e in _pitchers(d, w)]

    wo = walk_off(d)
    if wo and wo.get("kind") == "baserunning":
        return f"{W} walks off {L} {score}: {wo['text']}"
    if wo and not _batter_drove_it(wo):
        return f"{W} walks off {L} {score} as a run scores on {wo['batter']}'s strikeout"
    if wo:
        phrase = play_phrase(wo)
        return f"{wo['batter']} walks it off with {article(phrase)} {phrase} as {W} beats {L}, {score}"
    if "perfect_game" in keys and pitchers:
        return f"{_join(pitchers)} {'throws' if len(pitchers) == 1 else 'combine for'} a perfect game against {L}, {score}"
    if "no_hitter" in keys and pitchers:
        return (f"{pitchers[0]} no-hits {L} in a {score} win" if len(pitchers) == 1
                else f"{_join(pitchers)} combine to no-hit {L}, {score}")
    tp = _turning_point(d, w)
    deficit = swings["max_deficit"][w]["runs"]
    if deficit >= COMEBACK_RUNS:
        head = f"{W} storms back from {deficit} down to beat {L} {score}"
        if tp and tp["runs"]:
            head += f" behind {tp['batter']}'s {_lucky_phrase(tp)}"
        return head
    hero = max((e for e in d["box"][w] if _hero_phrase(e)), key=lambda e: (e["batting"]["HR"], e["rbi"] or 0),
               default=None)
    if ws - ls >= BLOWOUT_RUNS:
        return f"{W} routs {L} {score}" + (f" behind {hero['char']}'s {_hero_phrase(hero)}" if hero else "")
    if "shutout" in keys and pitchers:
        return f"{_join(pitchers)} blank{'s' if len(pitchers) == 1 else ''} {L} as {W} wins {score}"
    if tp and (tp["runs"] or tp["outcome"] in HITS):
        verb = "lifts" if ws - ls <= 3 else "powers"
        prep = "over" if ws - ls == 1 else "past"
        return f"{tp['batter']}'s {_lucky_phrase(tp)} in the {ordinal(tp['inning'])} {verb} {W} {prep} {L}, {score}"
    if hero:
        return f"{hero['char']}'s {_hero_phrase(hero)} leads {W} past {L}, {score}"
    return f"{W} beats {L}, {score}"


def _notes(d: dict, swings: dict, low: float | None, tp: dict | None, surp: list[dict], lk: dict) -> list[str]:
    g = d["game"]
    names = {t: d["linescore"][t]["player"] for t in SIDES}
    w = _winner(g)
    notes = []
    if w and not g["quitter"]:
        deficit = swings["max_deficit"][w]
        if deficit["runs"] >= 2:
            notes.append(f"{names[w]} trailed by {deficit['runs']} in the {ordinal(deficit['inning'])}"
                         + (f"; their win probability bottomed out at {round(low * 100)}%." if low is not None and low < 0.35 else "."))
        elif low is not None and low < 0.25:
            notes.append(f"{names[w]}'s win probability bottomed out at {round(low * 100)}%.")
        if tp and walk_off(d) is not tp and tp["runs"]:
            half = "top" if tp["half"] == 0 else "bottom"
            notes.append(f"Turning point: {tp['batter']}'s {_lucky_phrase(tp)} off {tp['pitcher']} in the {half} "
                         f"of the {ordinal(tp['inning'])} (+{round(_credit(tp, w) * 100)}%).")
    if swings["lead_changes"] >= 2:
        notes.append(f"The lead changed hands {swings['lead_changes']} times.")
    big = max(d["innings"], key=lambda h: h["runs"], default=None)
    if big and big["runs"] >= 3:
        notes.append(f"{names[big['batting_team']]} put up {big['runs']} in the {ordinal(big['inning'])}.")
    notes += _odds_notes(d, names, surp, lk, tp_ev=tp and tp["event_num"])
    notes += _defense_notes(d, names)
    near = [e["char"] for t in SIDES for e in d["box"][t]
            if sum(bool(e["batting"][k]) for k in ("1B", "2B", "3B", "HR")) == 3 and e["batting"]["H"] >= 3]
    for char in near:
        e = next(x for t in SIDES for x in d["box"][t] if x["char"] == char)
        missing = next(k for k in ("1B", "2B", "3B", "HR") if not e["batting"][k])
        notes.append(f"{char} was a {NOUN[missing]} short of the cycle.")
    return notes


def _defense_notes(d: dict, names: dict) -> list[str]:
    """A side whose fielders saved or cost FIELDING_NOTE_RUNS or more, with its best (or
    worst) play when that was theirs."""
    f = d.get("fielding") or {}
    notes = []
    for t in SIDES:
        x = (f.get("teams") or {}).get(t)
        if not x or abs(x["runs"]) < FIELDING_NOTE_RUNS:
            continue
        good = x["runs"] > 0
        note = f"{names[t]}'s defense {'saved' if good else 'cost'} {abs(x['runs']):.1f} runs"
        play = f.get("best_play" if good else "worst_play")
        if play and play["team"] == t and play.get("inning"):
            note += f" ({'best' if good else 'worst'} play: {play['char']} in the {ordinal(play['inning'])})"
        notes.append(note + ".")
    return notes


def _odds_notes(d: dict, names: dict, surp: list[dict], lk: dict, tp_ev: int | None) -> list[str]:
    """The top-ranked surprise that mattered, and a team whose hits were further from
    expected than chance alone usually puts them."""
    notes = []
    for s in surp:
        if s["stakes"] < NOTE_STAKES or s["event_num"] == tp_ev:
            continue  # the turning point's note already says it was lucky
        p = next(x for x in d["plays"] if x["event_num"] == s["event_num"])
        when = f"in the {ordinal(s['inning'])}"
        if s["kind"] == "robbed":
            notes.append(f"{names[other(s['team'])]} robbed {s['batter']} {when}: {s['why']}.")
        elif s["kind"] == "fooled":
            notes.append(f"{s['pitcher']} struck out {s['batter']} {when}, and {s['why']}.")
        else:
            label = "a long shot" if s["kind"] == "long_shot" else "a lucky break"
            notes.append(f"{s['batter']}'s {play_phrase(p)} {when} was {label}: {s['why']}.")
        break
    teams = lk["teams"]
    t = max(SIDES, key=lambda t: abs(teams[t]["z"] or 0))
    row = teams[t]
    if row["verdict"]:
        verb = "found holes" if row["verdict"] == "lucky" else "hit into tough luck"
        notes.append(f"{names[t]} {verb}: {row['hits']} hits on balls worth {row['xh']:.1f}, where chance alone "
                     f"gives or takes {row['sd']:.1f}.")
    return notes


def _tags(d: dict, swings: dict, feats: list[dict]) -> list[dict]:
    g = d["game"]
    w = _winner(g)
    keys = {f["key"] for f in feats if f["team"] == w}
    total = g["away_score"] + g["home_score"]
    margin = abs(g["away_score"] - g["home_score"])
    tags = []

    def tag(key, label):
        tags.append({"key": key, "label": label})

    if g["quitter"]:
        tag("quit", "Quit")
    if walk_off(d):
        tag("walk_off", "Walk-off")
    if w and swings["max_deficit"][w]["runs"] >= COMEBACK_RUNS and not g["quitter"]:
        tag("comeback", f"Comeback from {swings['max_deficit'][w]['runs']} down")
    for key, label in (("perfect_game", "Perfect game"), ("no_hitter", "No-hitter"), ("shutout", "Shutout")):
        if key in keys:
            tag(key, label)
            break
    if not g["quitter"] and g["innings_played"] < g["innings_selected"] and margin >= MERCY_RUNS:
        tag("mercy", "Mercy rule")
    elif w and margin >= BLOWOUT_RUNS and not g["quitter"]:
        tag("blowout", "Blowout")
    elif w and margin == 1 and not g["quitter"]:
        tag("nail_biter", "One-run game")
    if g["innings_played"] > g["innings_selected"]:
        tag("extras", f"{g['innings_played']} innings")
    if swings["lead_changes"] >= 3:
        tag("seesaw", f"{swings['lead_changes']} lead changes")
    innings = max(g["innings_played"], 1)
    if total >= SLUGFEST_RUNS_PER_INNING * innings:
        tag("slugfest", "Slugfest")
    elif total <= DUEL_RUNS_PER_INNING * innings and not g["quitter"]:
        tag("duel", "Pitchers' duel")
    return tags


def game_feats(d: dict) -> list[dict]:
    """Each team's milestones in this game: {key, team, char, detail, event_num}."""
    g = d["game"]
    feats: list[dict] = []

    def feat(key, team, char=None, detail=None, event_num=None):
        feats.append({"key": key, "team": team, "char": char, "detail": detail, "event_num": event_num})

    for team in SIDES:
        for e in d["box"][team]:
            b, c = e["batting"], e["char"]
            if b["1B"] and b["2B"] and b["3B"] and b["HR"]:
                feat("cycle", team, c, _bat_line(e))
            if b["HR"] >= 2:
                feat("multi_hr", team, c, f"{b['HR']} HR")
            if b["HR"] >= 3:
                feat("three_hr", team, c, f"{b['HR']} HR")
            if b["H"] >= 4:
                feat("four_hit", team, c, _bat_line(e))
            if (e.get("rbi") or 0) >= 5:
                feat("five_rbi", team, c, f"{e['rbi']} RBI")
            if b["K"] >= 3:
                feat("hat_trick", team, c, f"{b['K']} K")
            p = e.get("pitching")
            if p and p["K"] >= 7:
                feat("seven_k", team, c, _pit_line(e))

    prev = None
    for p in d["plays"]:
        team, ref = p["batting_team"], dict(char=p["batter"], event_num=p["event_num"])
        when = f"{'Top ' if p['half'] == 0 else 'Bot '}{p['inning']}"
        if p["outcome"] == "HR":
            if p["before"]["bases"] == 7:
                feat("grand_slam", team, detail=f"{when} off {p['pitcher']}", **ref)
            if (p.get("contact") or {}).get("swing_type") == "Star":
                feat("star_hr", team, detail=f"{when} off {p['pitcher']}", **ref)
            if prev and prev["outcome"] == "HR" and (prev["inning"], prev["half"]) == (p["inning"], p["half"]):
                feat("back_to_back", team, detail=f"{prev['batter']} and {p['batter']}, {when}", **ref)
        if p["outcome"] in HITS and _credit(p, team) >= CLUTCH_WPA:
            feat("clutch", team, detail=f"{play_phrase(p)}, {when} (+{round(_credit(p, team) * 100)}%)", **ref)
        lucky, long_shot, robbed = (_callout(p, k) for k in ("lucky", "long_shot", "robbed"))
        if lucky and lucky["p"] <= LUCKY_BREAK_P:
            feat("lucky_break", team, detail=f"{play_phrase(p)}, {when}: {lucky['why']}", **ref)
        if long_shot:
            feat("long_shot", team, detail=f"{when}: {long_shot['why']}", **ref)
        if robbed and _odds(p)["xba"] >= ROBBERY_XBA:
            feat("robbery", other(team), detail=f"{p['batter']}, {when}: {robbed['why']}", event_num=p["event_num"])
        prev = p
    wo = walk_off(d)
    if wo:
        if wo.get("kind") == "baserunning":
            runner = wo["runners"][0]["char"] if len(wo["runners"]) == 1 else None
            feat("walk_off", "home", runner, wo["text"], wo["event_num"])
        elif _batter_drove_it(wo):
            feat("walk_off", "home", wo["batter"], play_phrase(wo), wo["event_num"])
        else:
            feat("walk_off", "home", None, f"run scored on {wo['batter']}'s strikeout", wo["event_num"])
        if wo["outcome"] == "HR":
            feat("walk_off_hr", "home", wo["batter"], play_phrase(wo), wo["event_num"])

    for h in d["innings"]:
        bat = h["batting_team"]
        if h["runs"] >= BIG_INNING_RUNS:
            feat("big_inning", bat, detail=f"{h['runs']} runs in the {ordinal(h['inning'])}")
        plays = [p for p in d["plays"] if (p["inning"], p["half"]) == (h["inning"], h["half"])]
        ks = [p for p in plays if p["outcome"] == "K"]
        other_outs = sum(p["after"]["outs"] - p["before"]["outs"] for p in plays if p["outcome"] != "K")
        if len(ks) >= 3 and plays and plays[-1]["after"]["outs"] >= 3 and other_outs <= 0:
            pitchers = list(dict.fromkeys(p["pitcher"] for p in ks))
            char = pitchers[0] if len(pitchers) == 1 else None
            fld = other(bat)
            when = f"{'top' if h['half'] == 0 else 'bottom'} {ordinal(h['inning'])}"
            feat("k_side", fld, char, when)
            if len(plays) == 3 and sum(p["pitches"] for p in plays) == 9 \
                    and not any(p.get("inferred") for p in plays):
                feat("immaculate", fld, char, when)

    if not _finished(g):
        return feats
    w = _winner(g)
    swings = score_swings(d)
    for team in SIDES:
        opp = other(team)
        pitchers = _pitchers(d, team)
        solo = pitchers[0]["char"] if len(pitchers) == 1 else None
        if len(pitchers) == 1:
            feat("complete_game", team, solo, _pit_line(pitchers[0]))
        if g[f"{opp}_score"] == 0:
            feat("shutout", team, solo)
        if d["linescore"][opp]["H"] == 0:
            feat("no_hitter", team, solo)
            if not any(p["outcome"] in REACHED for p in d["plays"] if p["batting_team"] == opp):
                feat("perfect_game", team, solo)
    if w:
        l, margin = other(w), g[f"{w}_score"] - g[f"{other(w)}_score"]
        if swings["max_deficit"][w]["runs"] >= COMEBACK_RUNS:
            feat("comeback", w, detail=f"from {swings['max_deficit'][w]['runs']} down")
            if swings["max_lead"][l] >= COMEBACK_RUNS:
                feat("blown_lead", l, detail=f"led by {swings['max_lead'][l]}")
        if margin >= BLOWOUT_RUNS:
            feat("blowout", w, detail=f"won by {margin}")
        if g["innings_played"] > g["innings_selected"]:
            feat("extra_win", w, detail=f"{g['innings_played']} innings")
        if g["innings_played"] < g["innings_selected"] and margin >= MERCY_RUNS:
            feat("mercy", l, detail=f"lost by {margin} in {g['innings_played']} innings")
    return feats


def record_entries(d: dict) -> list[dict]:
    """Candidate values for each record in RECORDS, both teams: {key, team, char, value, event_num, detail}."""
    g = d["game"]
    out: list[dict] = []

    def entry(key, team, value, char=None, event_num=None, detail=None):
        if value is not None:
            out.append({"key": key, "team": team, "char": char, "value": value, "event_num": event_num,
                        "detail": detail})

    w = _winner(g)
    exc = excitement(d)["adjusted"]
    for team in SIDES:
        entry("runs", team, g[f"{team}_score"])
        entry("team_hits", team, d["linescore"][team]["H"])
        entry("team_hr", team, sum(e["batting"]["HR"] for e in d["box"][team]))
        halves = [h for h in d["innings"] if h["batting_team"] == team]
        if halves:
            h = max(halves, key=lambda h: h["runs"])
            entry("inning_runs", team, h["runs"], detail=f"{'top' if h['half'] == 0 else 'bottom'} {ordinal(h['inning'])}")
        entry("excitement", team, exc)
        for e in d["box"][team]:
            b = e["batting"]
            entry("char_hits", team, b["H"], e["char"], detail=_bat_line(e))
            entry("char_hr", team, b["HR"], e["char"], detail=_bat_line(e))
            entry("char_rbi", team, e.get("rbi") or 0, e["char"], detail=_bat_line(e))
            if e.get("pitching") and e["pitching"]["outs"]:
                entry("char_k", team, e["pitching"]["K"], e["char"], detail=_pit_line(e))
    for s in three_stars(d)[:1]:
        entry("char_wpa", s["team"], s["wpa"], s["char"], detail=" · ".join(s["lines"]))
    if w and _finished(g):
        entry("margin", w, g[f"{w}_score"] - g[f"{other(w)}_score"], detail=f"{g[f'{w}_score']}–{g[f'{other(w)}_score']}")
        entry("comeback_wp", w, lowest_wp(d, w))
    for c in d["contacts"]:
        team, char, ev = c["batting_team"], c["batter_char"], c["event_num"]
        when = f"{'Top ' if c['half'] == 0 else 'Bot '}{c['inning']} off {c['pitcher_char']}"
        if c["pa_outcome"] == "HR" and c["distance"] is not None:
            entry("longest_hr", team, round(c["distance"], 1), char, ev, when)
        if c["ball_power"] is not None:
            entry("hardest_hit", team, round(c["ball_power"]), char, ev, f"{NOUN.get(c['pa_outcome'], c['pa_outcome'])}, {when}")
        if c["max_height"] is not None:
            entry("highest", team, round(c["max_height"], 1), char, ev, f"{NOUN.get(c['pa_outcome'], c['pa_outcome'])}, {when}")
    for p in d["plays"]:
        team = p["batting_team"]
        when = f"{'Top ' if p['half'] == 0 else 'Bot '}{p['inning']}"
        entry("biggest_play", team, round(_credit(p, team), 4), p["batter"], p["event_num"], f"{play_phrase(p)}, {when}")
        o = _odds(p)
        if o.get("xba") is None or o["cell_n"] < MIN_CELL_N:
            continue
        if p["outcome"] in HITS:  # p: the chance a ball like it goes for that many bases
            entry("unlikeliest_hit", team, round(o["p"], 4), p["batter"], p["event_num"],
                  f"{play_phrase(p)}, {when} off {p['pitcher']}")
        elif p["outcome"] in OUTS_IN_PLAY:
            entry("robbery", other(team), round(o["xba"], 4), p["batter"], p["event_num"],
                  f"{p['batter']}'s {NOUN.get(p['outcome'], p['outcome'])}, {when}")
    return out


def game_story(d: dict) -> dict:
    g = d["game"]
    feats = game_feats(d)
    swings = score_swings(d)
    w = _winner(g)
    low = lowest_wp(d, w) if w else None
    tp = _turning_point(d, w) if w else None
    surp = surprises(d)
    lk = luck(d)
    return {
        "headline": _headline(d, swings, feats),
        "notes": _notes(d, swings, low, tp, surp, lk),
        "tags": _tags(d, swings, feats),
        "stars": three_stars(d),
        "excitement": excitement(d),
        "winner": w,
        "winner_low_wp": low,
        "turning_point": _play_ref(tp, w) if tp else None,
        **swings,
        "longest_hit": _longest_hit(d),
        "hardest_hit": _hardest_hit(d),
        "feats": [{**f, "name": ACHIEVEMENTS[f["key"]][0], "kind": ACHIEVEMENTS[f["key"]][2]} for f in feats],
        "surprises": surp,
        "luck": lk,
        "moments": moments(d, surp),
    }
