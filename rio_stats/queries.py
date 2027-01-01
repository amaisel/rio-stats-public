"""Read queries shared by the CLI and the API. Everything returns JSON-safe data.

`bs` is the loaded BaselineSet or None (no community sync yet), in which case
default weights and a default run distribution are used. Each game is measured
against the pool for its own rule set, and against your games under that rule set
with the same kind of opponent (CPU or human); stats that span them combine the
per-bucket values weighted by PA (batting) or outs (pitching).

`side` picks whose stats: "mine" (the side you played), "opp" (the side you played
against) or None (everyone, including games you weren't in).
"""

import math
import sqlite3
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import pairwise
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .baselines import (
    DEFAULT_XBA_META, POWER_BIN, BaselineSet, Baselines, angle_bin, angle_bounds, calibrate, fip_constant,
    fip_weights, landing_table, launch_deg, power_bin, scoring, win_prob, xba_lookup,
)
from . import findings
from .batted import BALL_TYPES, BUNT_SWINGS, bat_spot, bat_zone, describe as describe_pa, flight as ball_flight
from .fences import homer as homer_flight
from .fielding import (
    FIELD_MIN_BATTERS, FIELD_SHRINK_ARM, FIELD_SHRINK_BALLS, FIELD_SHRINK_BATTERS, POSITIONS, credits as fielding_credits,
    rate as fielding_rate, tally as fielding_tally,
)
from .odds import (
    MIN_CELL_N, BALLS_IN_PLAY, attach as attach_odds, ball_cell, char_rates, landing_cell, play_odds, shift,
)
from .pitching import NOT_AB as PITCH_NOT_AB, breakdown, is_swing, mark_sequence, pitch_label
from .story import game_story, luck_verdict
from .stats import (
    BAT_KEYS, FIP_WEIGHTS, Weights, auc, batting_line, box_batting_counts, box_pitching_counts, logit_offset, pitching_line,
    shrink, wrc_plus,
)

HITS = {"1B", "2B", "3B", "HR"}
TOTAL_BASES = {"1B": 1, "2B": 2, "3B": 3, "HR": 4}
STAT_ALIASES = {"wRC+": "wRC_plus", "wrc+": "wRC_plus", "wpa": "WPA", "pwpa": "pWPA", "AB/HR": "AB_HR", "ab/hr": "AB_HR"}
XBH = {"2B", "3B", "HR"}
SHRINK_PA = 100
SHRINK_OUTS = 60
# A rule set's league in your games against one kind of opponent is blended with this
# much of the pool's league, so one you've played once doesn't get a league of one game.
LEAGUE_PRIOR_PA = 200
LEAGUE_PRIOR_OUTS = 150
PITCHING_STATS = {"ERA", "ERA_g", "WHIP", "FIP", "K9", "BB9", "HR9"}
LOWER_IS_BETTER = {"ERA", "ERA_g", "WHIP", "FIP", "BB9", "HR9", "AB_HR"}
SIDES = ("mine", "opp")
WP_EPS = 1e-9  # an event that moved win probability less than this moved nothing
CPU = "CPU"  # how Rio names the computer player (parse.PLAYER_ALIASES folds "CPU_bot" into it)
FIELDING_PRIOR_SD = 0.5  # the fielding offset's normal prior on the logit scale (_fielding)
OPPONENT_NAMES = {"cpu": "CPU", "human": "humans"}


def _round(v, nd=3):
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else round(v, nd)
    if isinstance(v, dict):
        return {k: _round(x, nd) for k, x in v.items()}
    if isinstance(v, list):
        return [_round(x, nd) for x in v]
    return v


def _weights(b: Baselines | None) -> Weights:
    return b.weights if b else Weights.default()


def _pick(bs: BaselineSet | None, tag_set_id) -> Baselines | None:
    return bs.for_tag_set(tag_set_id) if bs else None


def opponent_kind(g: dict) -> str:
    """"cpu" if the CPU played this game, else "human". The CPU scores about 50% more than
    people do, so your games are calibrated and measured against per kind of opponent."""
    return "cpu" if CPU in (g["away_player"], g["home_player"]) else "human"


def fielder_kind(g: dict, team: str) -> str:
    """Who was in the field when `team` fielded: "you", the "cpu" or a "human" opponent."""
    if g[f"{team}_player"] == CPU:
        return "cpu"
    return "you" if g["my_side"] == team else "human"


def _bucket(bs: BaselineSet | None, g: dict) -> tuple[str | None, str]:
    """What a game (or a char_games row joined to its game) is measured against: the pool
    for its rule set, and your games under that rule set against the same kind of opponent."""
    return (bs.key_for(g["tag_set_id"]) if bs else None), opponent_kind(g)


def _wmean(pairs) -> float | None:
    pairs = [(v, n) for v, n in pairs if v is not None and n]
    total = sum(n for _, n in pairs)
    return sum(v * n for v, n in pairs) / total if total else None


def _iso(ts) -> str | None:
    return datetime.fromtimestamp(ts).isoformat(timespec="minutes") if ts else None


def _side_sql(side: str | None, team_col: str) -> str:
    if side == "mine":
        return f" AND g.my_side IS NOT NULL AND {team_col} = g.my_side"
    if side == "opp":
        return f" AND g.my_side IS NOT NULL AND {team_col} != g.my_side"
    return ""


def _on_side(side: str | None, team: str, my_side: str | None) -> bool:
    if side == "mine":
        return my_side == team
    if side == "opp":
        return my_side is not None and my_side != team
    return True


def _game_summary(g: dict) -> dict:
    side = g["my_side"]
    out = {
        "game_id": g["game_id"],
        "date": _iso(g["start_ts"]),
        "stadium": g["stadium"],
        "away_player": g["away_player"],
        "home_player": g["home_player"],
        "away_score": g["away_score"],
        "home_score": g["home_score"],
        "innings_played": g["innings_played"],
        "innings_selected": g["innings_selected"],
        "quitter": g["quitter"],
        "tag_set_id": g["tag_set_id"],
        "my_side": side,
        "opponent": None,
        "my_score": None,
        "opp_score": None,
        "result": None,
    }
    if side:
        opp = "home" if side == "away" else "away"
        mine, theirs = g[f"{side}_score"], g[f"{opp}_score"]
        out.update(opponent=g[f"{opp}_player"], my_score=mine, opp_score=theirs,
                   result="W" if mine > theirs else "L" if mine < theirs else "T")
    return out


def _bound(value, *, end: bool) -> float | None:
    """Epoch bound from a local date (the whole day) or datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, date):
        day = value
    else:
        try:
            if len(str(value)) > 10:
                return datetime.fromisoformat(str(value)).timestamp()
            day = date.fromisoformat(str(value))
        except ValueError:
            raise ValueError(f"invalid date {value!r}: use YYYY-MM-DD or YYYY-MM-DDTHH:MM") from None
    start = datetime.combine(day + timedelta(days=1) if end else day, time.min)
    return start.timestamp() - (1e-6 if end else 0)


def list_games(conn: sqlite3.Connection, *, last: int | None = None, vs: str | None = None,
               stadium: str | None = None, since=None, until=None) -> list[dict]:
    """Newest first (games with the same start time by game id). `since`/`until` are local
    dates (inclusive) or datetimes."""
    sql, args = "SELECT * FROM games WHERE 1=1", []
    if vs:
        sql += " AND (away_player = ? OR home_player = ?)"
        args += [vs, vs]
    if stadium:
        sql += " AND stadium = ?"
        args.append(stadium)
    lo, hi = _bound(since, end=False), _bound(until, end=True)
    if lo is not None:
        sql += " AND start_ts >= ?"
        args.append(lo)
    if hi is not None:
        sql += " AND start_ts <= ?"
        args.append(hi)
    sql += " ORDER BY start_ts DESC, game_id DESC"
    if last:
        sql += " LIMIT ?"
        args.append(last)
    return [_game_summary(dict(r)) for r in conn.execute(sql, args)]


def _bat(rows, w: Weights | None) -> dict:
    return batting_line(box_batting_counts(rows), w)


def _pit(rows, lg: dict | None, innings: float = 9) -> dict:
    """Pitching line with FIP on `lg`'s constant and weights (a _league context)."""
    return pitching_line(box_pitching_counts(rows), lg["fip_const"] if lg else None, innings,
                         lg["fip_weights"] if lg else FIP_WEIGHTS)


def _describe(e: dict, how: dict) -> str:
    """"Top 3 Mario vs Bowser: flied out to center, 1 run scored"."""
    half = "Top " if e["half"] == 0 else "Bot "
    runs = e["runs_on_play"]
    tail = f", {runs} run{'s' if runs != 1 else ''} scored" if runs else ""
    return f"{half}{e['inning']} {e['batter_char']} vs {e['pitcher_char']}: {how['text'] or e['pa_outcome']}{tail}"


def _pitch_result(pe: dict, nxt: dict | None, contact: dict | None) -> str:
    """What one event of a plate appearance was: a pickoff throw, the PA's outcome, or a
    ball, foul or strike read from the count change."""
    if pe["pickoff"]:
        return "Pickoff"
    if pe["pa_end"]:
        return pe["pa_outcome"]
    if nxt and nxt["balls"] > pe["balls"]:
        return "Ball"
    if contact and contact.get("primary_result") == "Foul":
        return "Foul"
    if nxt and nxt["strikes"] > pe["strikes"]:
        return "Strike"
    return "Pitch"


def _bases(runners: list[dict], key: str) -> tuple[int, dict[str, str]]:
    """Base bitmask and who is on each base, from runner rows whose `key` is a base number."""
    mask, on = 0, {}
    for r in runners:
        base = r[key]
        if base in (1, 2, 3) and r["char"]:
            mask |= 1 << (base - 1)
            on[f"{base}B"] = r["char"]
    return mask, on


def _score_after(e: dict) -> list[int]:
    runs = e["runs_on_play"] or 0
    return [e["away_score"] + (runs if e["batting_team"] == "away" else 0),
            e["home_score"] + (runs if e["batting_team"] == "home" else 0)]


def _state_after(e: dict, nxt: dict | None, runners_by_ev: dict[int, list[dict]]) -> tuple[bool, int, int, dict]:
    """Whether the half goes on, and the outs, bases and runners just after event `e`.
    The next event is the repaired truth; the last event of a half (or of the game)
    falls back to the runner results."""
    if nxt and (nxt["inning"], nxt["half"]) == (e["inning"], e["half"]):
        on = {r["slot"]: r["char"] for r in runners_by_ev.get(nxt["event_num"], [])
              if r["slot"] in ("1B", "2B", "3B") and r["char"]}
        return True, nxt["outs"], nxt["base_state_before"], on
    outs = min(3, e["outs"] + (e["outs_on_play"] or 0))
    bases, on = (0, {}) if outs >= 3 else _bases(runners_by_ev.get(e["event_num"], []), "result_base")
    return False, outs, bases, on


BASE_NAMES = {1: "1B", 2: "2B", 3: "3B", 4: "home"}


def _running(e: dict, nxt: dict | None, runners_by_ev: dict[int, list[dict]]) -> list[dict]:
    """Runners whose base or out changed on an event that ended no plate appearance (a
    steal, caught stealing or pickoff). Rio's Steal flag only means the runner took off,
    and the runner's own result base isn't reliable here, so where the runner is comes
    from the next event: on a later base is a steal, out is caught (or picked off)."""
    same_half = bool(nxt and (nxt["inning"], nxt["half"]) == (e["inning"], e["half"]))
    next_base = {r["char"]: r["initial_base"] for r in runners_by_ev.get(nxt["event_num"], [])
                 if r["slot"] != "batter"} if same_half else {}
    out = []
    for r in runners_by_ev.get(e["event_num"], []):
        if r["slot"] == "batter" or r["initial_base"] not in (1, 2, 3) or not r["char"]:
            continue
        stole = r.get("steal") not in (None, "None")
        if r["out_type"] not in (None, "None"):
            to = "out"
        elif r["result_base"] == 4 or (same_half and r["char"] not in next_base and e["runs_on_play"]):
            to = 4
        elif (next_base.get(r["char"]) or 0) > r["initial_base"]:
            to = next_base[r["char"]]
        else:
            continue
        base = BASE_NAMES[r["initial_base"]]
        if to == "out":
            text = (f"{r['char']} picked off at {base}" if e["pickoff"]
                    else f"{r['char']} caught stealing {BASE_NAMES[r['initial_base'] + 1]}" if stole
                    else f"{r['char']} out at {BASE_NAMES[r['initial_base'] + 1]}")
        else:
            text = f"{r['char']} stole {BASE_NAMES[to]}" if stole else (
                f"{r['char']} scored" if to == 4 else f"{r['char']} took {BASE_NAMES[to]}")
        out.append({"char": r["char"], "from": r["initial_base"], "to": "home" if to == 4 else to,
                    "stole": stole, "text": text})
    return out


def final_wp(g: dict) -> float:
    """Home win probability once the game is over: a win, a loss or a tie (0.5)."""
    if g["home_score"] > g["away_score"]:
        return 1.0
    return 0.0 if g["home_score"] < g["away_score"] else 0.5


def _state_swing(b: Baselines | None, *, innings_selected: int, inning: int, half: int,
                 outs: int, base_state: int, diff: int) -> float:
    """How far apart a single and an out leave the home team's win probability.

    A single scores the runners on second and third, moves a runner from first to second
    and puts the batter on first. An out adds one, or ends the half. A single that puts
    home ahead in the last inning ends the game, and so does the last out of it."""
    innings_selected = innings_selected or 9
    if outs + 1 >= 3:
        if half == 0:
            wp_out = win_prob(b, innings_selected=innings_selected, inning=inning, half=1,
                              outs=0, base_state=0, diff=diff)
        elif inning >= innings_selected and diff != 0:
            wp_out = 1.0 if diff > 0 else 0.0
        else:
            wp_out = win_prob(b, innings_selected=innings_selected, inning=inning + 1, half=0,
                              outs=0, base_state=0, diff=diff)
    else:
        wp_out = win_prob(b, innings_selected=innings_selected, inning=inning, half=half,
                          outs=outs + 1, base_state=base_state, diff=diff)
    runs_1b = ((base_state >> 1) & 1) + ((base_state >> 2) & 1)
    bases_1b = 1 | (2 if (base_state & 1) else 0)
    diff_1b = diff - runs_1b if half == 0 else diff + runs_1b
    if half == 1 and inning >= innings_selected and diff_1b > 0:
        wp_1b = 1.0
    else:
        wp_1b = win_prob(b, innings_selected=innings_selected, inning=inning, half=half,
                         outs=outs, base_state=bases_1b, diff=diff_1b)
    return abs(wp_1b - wp_out)


def _leverage_index(b: Baselines | None, *, innings_selected: int, inning: int, half: int,
                    outs: int, base_state: int, diff: int) -> float:
    """Single-versus-out swing in this state, divided by the same swing on the first
    pitch of a game (inning 1, nobody on, nobody out, tied). 1.0 is that first pitch."""
    here = _state_swing(b, innings_selected=innings_selected, inning=inning, half=half,
                        outs=outs, base_state=base_state, diff=diff)
    opening = _state_swing(b, innings_selected=innings_selected, inning=1, half=0,
                           outs=0, base_state=0, diff=0)
    # Without a run distribution, a single and an out are the same guess. No index then.
    return here / opening if opening else None


def _plays(g: dict, events: list[dict], b: Baselines | None,
           contacts_by_ev: dict[int, dict] | None = None,
           runners_by_ev: dict[int, list[dict]] | None = None) -> tuple[list[float], float, list[dict], list[dict]]:
    """Home win probability before each event; where the last event left it; one row per
    PA with the game state (outs, bases, score, win probability) just before and just
    after it; and one row per other event that moved win probability (`baserunning`).

    A PA is credited with its last event's change only. Steals, caught stealing and
    pickoffs earlier in it, or an inning that ends on one, are baserunning rows, so plays
    and baserunning together add up to the whole game. A quit game ends where its last
    event left it: the jump to the final result is the game's `quit` step, credited to
    nobody (game_detail)."""
    contacts_by_ev = contacts_by_ev or {}
    runners_by_ev = runners_by_ev or {}
    inn_sel = g["innings_selected"] or 9

    def wp_at(e: dict) -> float:
        return win_prob(b, innings_selected=inn_sel, inning=e["inning"],
                        half=e["half"], outs=e["outs"], base_state=e["base_state_before"],
                        diff=e["home_score"] - e["away_score"])

    wps = [wp_at(e) for e in events]
    end_wp = final_wp(g)
    if g["quitter"] and events:
        # Rio's last event in a quit game is often the quit itself (no pitch, junk outs),
        # so it counts only if it finished a PA; otherwise the game ends where it started.
        last = events[-1]
        end_wp = wps[-1]
        if last["pa_end"]:
            _, outs, bases, _ = _state_after(last, None, runners_by_ev)
            a, h = _score_after(last)
            inning, half = (last["inning"], last["half"]) if outs < 3 else (
                (last["inning"], 1) if last["half"] == 0 else (last["inning"] + 1, 0))
            end_wp = win_prob(b, innings_selected=inn_sel, inning=inning, half=half, outs=outs % 3,
                              base_state=bases if outs < 3 else 0, diff=h - a)
    plays, baserunning = [], []
    pa_events: list[dict] = []
    for i, e in enumerate(events):
        if pa_events and (e["inning"], e["half"], e["batter_roster_loc"]) != (
            pa_events[-1]["inning"], pa_events[-1]["half"], pa_events[-1]["batter_roster_loc"]
        ):
            pa_events = []
        pa_events.append(e)
        after_wp = wps[i + 1] if i + 1 < len(wps) else end_wp
        delta = after_wp - wps[i]
        nxt = events[i + 1] if i + 1 < len(events) else None
        if not e["pa_end"]:
            if abs(delta) > WP_EPS:
                running = _running(e, nxt, runners_by_ev)
                _, outs_after, bases_after, on_after = _state_after(e, nxt, runners_by_ev)
                baserunning.append({
                    "kind": "baserunning", "event_num": e["event_num"], "inning": e["inning"], "half": e["half"],
                    "batting_team": e["batting_team"], "batter": e["batter_char"], "pitcher": e["pitcher_char"],
                    "outcome": None, "runs": e["runs_on_play"] or 0, "pickoff": bool(e["pickoff"]),
                    "runners": running,
                    "text": "; ".join(r["text"] for r in running) or "runners moved",
                    "wpa_home": delta,
                    "wpa_mine": (delta if g["my_side"] == "home" else -delta) if g["my_side"] else None,
                    "before": {"outs": e["outs"], "bases": e["base_state_before"],
                               "score": [e["away_score"], e["home_score"]], "home_wp": wps[i]},
                    "after": {"outs": outs_after, "bases": bases_after, "runners": on_after,
                              "score": _score_after(e), "home_wp": after_wp},
                })
            continue
        runs = e["runs_on_play"] or 0
        runners = runners_by_ev.get(e["event_num"], [])
        on_before = {r["slot"]: r["char"] for r in runners if r["slot"] in ("1B", "2B", "3B") and r["char"]}
        score_after = _score_after(e)
        next_in_half, outs_after, bases_after, on_after = _state_after(e, nxt, runners_by_ev)

        moves = []
        for r in runners:
            if r["slot"] == "batter" or r["initial_base"] not in (1, 2, 3):
                continue
            if r["result_base"] == 4:
                moves.append({"char": r["char"], "from": r["initial_base"], "to": "home"})
            elif r["out_type"] not in (None, "None"):
                moves.append({"char": r["char"], "from": r["initial_base"], "to": "out"})
            elif r["result_base"] in (1, 2, 3) and r["result_base"] != r["initial_base"] and (
                not next_in_half or on_after.get(f"{r['result_base']}B") == r["char"]
            ):  # on the rare event Rio botches, the next event is right about who is where
                moves.append({"char": r["char"], "from": r["initial_base"], "to": r["result_base"]})
        # Rio's Steal flag only means the runner took off. It's a steal if he is on a later
        # base on the next event (his own result base isn't reliable here) and caught
        # stealing if he's out. On the PA's last event any running is part of the play.
        steals = []
        for k, pe in enumerate(pa_events[:-1]):
            next_base = {r["char"]: r["initial_base"] for r in runners_by_ev.get(pa_events[k + 1]["event_num"], [])
                         if r["slot"] != "batter"}
            for r in runners_by_ev.get(pe["event_num"], []):
                if r["slot"] == "batter" or r.get("steal") in (None, "None"):
                    continue
                caught = r["out_type"] not in (None, "None")
                if caught or (next_base.get(r["char"]) or 0) > r["initial_base"]:
                    steals.append({"char": r["char"], "from_base": r["slot"], "to_base": r["initial_base"] + 1,
                                   "caught": caught})

        pitch_seq = []
        for k, pe in enumerate(pa_events):
            if pe.get("inferred"):  # a stand-in PA Rio never logged: no pitch to show
                continue
            # The pitch's own fields are on its event (every pitch since parse version 9);
            # a game parsed before that, or a community one, may only have them on a contact.
            pc = contacts_by_ev.get(pe["event_num"])
            src = pe if pe.get("pitch_type") is not None else (pc or {})
            swing = (pc.get("swing_type") if pc else None) or pe.get("swing")
            pitch_seq.append({
                "balls": pe["balls"], "strikes": pe["strikes"],
                "result": _pitch_result(pe, pa_events[k + 1] if k + 1 < len(pa_events) else None, pc),
                "pitch_type": src.get("pitch_type"),
                "charge_type": src.get("charge_type"),
                "pitch": pitch_label(src.get("pitch_type"), src.get("charge_type"), src.get("star_pitch")),
                "star_pitch": bool(src.get("star_pitch")),
                "swing_type": swing,
                "in_zone": bool(src["in_zone"]) if src.get("in_zone") is not None else None,
            })
        li = _leverage_index(b, innings_selected=inn_sel, inning=e["inning"], half=e["half"],
                             outs=e["outs"], base_state=e["base_state_before"],
                             diff=e["home_score"] - e["away_score"])
        end_c = contacts_by_ev.get(e["event_num"])
        how = describe_pa(e["pa_outcome"], e, end_c, next((r for r in runners if r["slot"] == "batter"), None))
        if e.get("inferred"):
            how = {**how, "text": f"{how['text'] or e['pa_outcome']} (not logged by Rio)"}
        contact = None
        if end_c and (end_c.get("contact_type") is not None or end_c.get("ball_power") is not None):
            contact = {
                "contact_type": end_c.get("contact_type"),
                "swing_type": end_c.get("swing_type"),
                "ball_power": end_c.get("ball_power"),
                "launch_angle": launch_deg(end_c["vert_angle"]) if end_c.get("vert_angle") is not None else None,
                "distance": (math.hypot(end_c["landing_x"], end_c["landing_z"])
                             if end_c.get("landing_x") is not None and end_c.get("landing_z") is not None else None),
            }

        plays.append({
            "event_num": e["event_num"], "inning": e["inning"], "half": e["half"],
            "batting_team": e["batting_team"], "batter": e["batter_char"], "pitcher": e["pitcher_char"],
            "batter_roster_loc": e["batter_roster_loc"],
            "outcome": e["pa_outcome"], "runs": runs, "rbi": e["rbi"] or 0,
            "score_after": score_after,
            "wpa_home": delta,
            "wpa_mine": (delta if g["my_side"] == "home" else -delta) if g["my_side"] else None,
            "li": li,
            "before": {"outs": e["outs"], "bases": e["base_state_before"], "runners": on_before,
                       "score": [e["away_score"], e["home_score"]], "home_wp": wps[i]},
            "after": {"outs": outs_after, "bases": bases_after, "runners": on_after,
                      "score": score_after, "home_wp": after_wp},
            "moves": moves,
            "steals": steals,
            "inferred": bool(e.get("inferred")),
            "pitches": sum(pt["result"] != "Pickoff" for pt in pitch_seq),
            "pitch_seq": pitch_seq,
            "contact": contact,
            "how": how,
            "description": _describe(e, how),
        })
        pa_events = []
    return wps, end_wp, plays, baserunning


def _batting_credit(p: dict) -> float:
    """WPA from the batting team's point of view: the batter gets +this, the pitcher -this."""
    return p["wpa_home"] if p["batting_team"] == "home" else -p["wpa_home"]


def _other(team: str) -> str:
    return "home" if team == "away" else "away"


def _running_credits(r: dict) -> list[tuple[str, float]]:
    """A baserunning row's WPA split evenly among the runners who moved (batting team's view)."""
    credit = _batting_credit(r)
    return [(m["char"], credit / len(r["runners"])) for m in r["runners"]]


def _wpa_leaders(plays: list[dict], baserunning: list[dict]) -> dict:
    """Batters get their PAs' WPA and runners their baserunning; pitchers are charged
    with both, so the pitchers' total is minus the batting team's."""
    bat: dict[tuple, list] = defaultdict(lambda: [0.0, 0])
    pit: dict[tuple, list] = defaultdict(lambda: [0.0, 0])
    run: dict[tuple, list] = defaultdict(lambda: [0.0, 0])
    for p in plays:
        credit = _batting_credit(p)
        b = bat[(p["batter"], p["batting_team"])]
        b[0] += credit
        b[1] += 1
        q = pit[(p["pitcher"], _other(p["batting_team"]))]
        q[0] -= credit
        q[1] += 1
    for r in baserunning:
        for char, credit in _running_credits(r):
            m = run[(char, r["batting_team"])]
            m[0] += credit
            m[1] += 1
        pit[(r["pitcher"], _other(r["batting_team"]))][0] -= _batting_credit(r)

    def rows(d, n_key):
        out = [{"char": c, "team": t, "wpa": v, n_key: n} for (c, t), (v, n) in d.items()]
        return sorted(out, key=lambda r: r["wpa"], reverse=True)

    return {"batters": rows(bat, "pa"), "pitchers": rows(pit, "bf"), "baserunners": rows(run, "events")}


def _build_innings(plays: list[dict], events: list[dict]) -> list[dict]:
    """One row per half-inning: who batted, what they did, and how the game state moved."""
    by_half: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for p in plays:
        by_half[(p["inning"], p["half"])].append(p)
    runs_by_half: dict[tuple[int, int], int] = defaultdict(int)
    for e in events:
        runs_by_half[(e["inning"], e["half"])] += e["runs_on_play"] or 0
    out = []
    for (inn, half), ps in sorted(by_half.items()):
        pitchers = list(dict.fromkeys(p["pitcher"] for p in ps))
        out.append({
            "inning": inn,
            "half": half,
            "batting_team": ps[0]["batting_team"],
            "runs": runs_by_half[(inn, half)],
            "hits": sum(p["outcome"] in HITS for p in ps),
            "pa": len(ps),
            "pitchers": pitchers,
            "score_before": ps[0]["before"]["score"],
            "score_after": ps[-1]["after"]["score"],
            "home_wp_before": ps[0]["before"]["home_wp"],
            "home_wp_after": ps[-1]["after"]["home_wp"],
        })
    return out


def _build_scorecard(chars: list[dict], plays: list[dict]) -> dict:
    """One row per batter in roster order, one cell per time through the order."""
    out = {}
    for team in ("away", "home"):
        turns: list[dict[int, dict]] = []
        prev_loc = 999
        for p in (p for p in plays if p["batting_team"] == team):
            loc = p["batter_roster_loc"] if p["batter_roster_loc"] is not None else 0
            if not turns or loc <= prev_loc or loc in turns[-1]:
                turns.append({})
            turns[-1][loc] = {
                "event_num": p["event_num"], "inning": p["inning"], "half": p["half"],
                "outcome": p["outcome"], "runs": p["runs"], "rbi": p["rbi"],
                "li": p["li"], "pitches": p["pitches"], "description": p["description"],
            }
            prev_loc = loc
        rows = []
        for c in (c for c in chars if c["team"] == team):
            loc = c["roster_loc"]
            rows.append({
                "roster_loc": loc, "char": c["char"],
                "captain": bool(c["captain"]), "superstar": bool(c.get("superstar")),
                "turns": [t.get(loc) for t in turns],
            })
        out[team] = {"turns": len(turns), "rows": rows}
    return out


def _mound(events: list[dict]) -> dict:
    """Pitcher stints (stamina at the first pitch of the stint and the last) and the
    star bank at the end of each inning. The state a pitch was thrown in."""
    stints: list[dict] = []
    current: dict[str, int | None] = {"away": None, "home": None}
    for e in events:
        if e.get("pickoff"):
            continue
        team = "home" if e["batting_team"] == "away" else "away"
        idx = current[team]
        if e.get("inferred"):  # no pitch: its result goes to its pitcher's stint, opened if need be
            if idx is None or stints[idx]["pitcher"] != e["pitcher_char"]:
                stints.append({
                    "team": team, "pitcher": e["pitcher_char"],
                    "start_inning": e["inning"], "end_inning": e["inning"],
                    "pitches": 0, "start_stamina": None, "end_stamina": None,
                    "runs": 0, "hits": 0, "k": 0,
                })
                idx = current[team] = len(stints) - 1
            stints[idx]["runs"] += e["runs_on_play"] or 0
            stints[idx]["hits"] += e["pa_outcome"] in HITS
            stints[idx]["k"] += e["pa_outcome"] == "K"
            continue
        same = idx is not None and stints[idx]["pitcher"] == e["pitcher_char"]
        if same:
            s = stints[idx]
            if s["pitches"] == 0:  # opened by a stand-in: his first pitch sets the start
                s["start_stamina"] = e["pitcher_stamina"]
            s["end_inning"] = e["inning"]
            s["pitches"] += 1
            s["end_stamina"] = e["pitcher_stamina"]
        else:
            s = {
                "team": team, "pitcher": e["pitcher_char"],
                "start_inning": e["inning"], "end_inning": e["inning"],
                "pitches": 1, "start_stamina": e["pitcher_stamina"], "end_stamina": e["pitcher_stamina"],
                "runs": 0, "hits": 0, "k": 0,
            }
            stints.append(s)
            current[team] = len(stints) - 1
        if e["pa_end"]:
            s["runs"] += e["runs_on_play"] or 0
            if e["pa_outcome"] in HITS:
                s["hits"] += 1
            if e["pa_outcome"] == "K":
                s["k"] += 1
    stars: dict[int, dict] = {}
    for e in events:
        row = stars.setdefault(e["inning"], {"inning": e["inning"], "away": e["away_stars"],
                                              "home": e["home_stars"], "star_chances": 0})
        if e["away_stars"] is not None:
            row["away"] = e["away_stars"]
        if e["home_stars"] is not None:
            row["home"] = e["home_stars"]
        if e.get("star_chance") and e["pa_end"] and not e.get("inferred"):
            row["star_chances"] += 1
    return {"stints": stints, "stars": [stars[k] for k in sorted(stars)]}


_PITCH_WORD = {"ChangeUp": "changeup", "Changeup": "changeup", "Charge": "charge", "Curve": "curve",
               "Slider": "slider"}


def _pitch_word(name: str, n: int) -> str:
    word = _PITCH_WORD.get(name, (name or "pitch").lower())
    if n == 1:
        return f"1 {word}"
    return f"{n} {word}s" if word != "changeup" else f"{n} changeups"


def _pitch_line(events: list[dict], contacts_by_ev: dict[int, dict]) -> str | None:
    """One sentence for the game: what was thrown (every pitch; in a game parsed before
    events kept the pitch, only those the bat met), and how many at-bats died on pitch one."""
    pas = [e for e in events if e["pa_end"] and not e.get("inferred")]
    if not pas:
        return None
    first = sum(e["balls"] == 0 and e["strikes"] == 0 for e in pas)
    by: Counter = Counter()
    wide: Counter = Counter()
    stars = 0
    for e in events:
        pc = e if e.get("pitch_type") else contacts_by_ev.get(e["event_num"])
        if not pc or not pc.get("pitch_type"):
            continue
        kind = pitch_label(pc["pitch_type"], pc.get("charge_type"), 0)
        by[kind] += 1
        if pc.get("in_zone") == 0:
            wide[kind] += 1
        if pc.get("star_pitch"):
            stars += 1
    bits = []
    for name, n in by.most_common():
        bit = _pitch_word(name, n)
        if wide[name]:
            bit += f" ({wide[name]} out of the zone)"
        bits.append(bit)
    ended = f"{first} of {len(pas)} at-bats ended on the first pitch."
    if not bits:
        return ended
    star = ""
    if stars:
        star = f" {stars} star pitch." if stars == 1 else f" {stars} star pitches."
    lead = "Thrown" if any(e.get("pitch_type") for e in events) else "The bat met"
    return f"{ended} {lead}: {_pitch_list(bits)}.{star}"


def _pitch_list(bits: list[str]) -> str:
    if len(bits) == 1:
        return bits[0]
    if len(bits) == 2:
        return f"{bits[0]} and {bits[1]}"
    return ", ".join(bits[:-1]) + f" and {bits[-1]}"


def game_detail(conn: sqlite3.Connection, game_id: int, bs: BaselineSet | None) -> dict | None:
    row = conn.execute("SELECT * FROM games WHERE game_id = ?", (game_id,)).fetchone()
    if not row:
        return None
    g = dict(row)
    ctx = _Context(conn, bs)
    key = ctx.key(g)
    b, lg = ctx.b(key), ctx.league(key)
    w = lg["weights"]
    events = [dict(r) for r in conn.execute(
        "SELECT * FROM events WHERE game_id = ? ORDER BY event_num", (game_id,))]
    chars = [dict(r) for r in conn.execute(
        "SELECT * FROM char_games WHERE game_id = ? ORDER BY team, roster_loc", (game_id,))]
    contacts_by_ev = {r["event_num"]: dict(r) for r in conn.execute(
        "SELECT * FROM contacts WHERE game_id = ?", (game_id,))}
    runners_by_ev: dict[int, list[dict]] = defaultdict(list)
    for r in conn.execute("SELECT * FROM runners WHERE game_id = ?", (game_id,)):
        runners_by_ev[r["event_num"]].append(dict(r))

    n_innings = max([g["innings_played"] or 0] + [e["inning"] for e in events])
    linescore = {}
    for team in ("away", "home"):
        per = [0] * n_innings
        for e in events:
            if e["batting_team"] == team:
                per[e["inning"] - 1] += e["runs_on_play"] or 0
        team_rows = [c for c in chars if c["team"] == team]
        linescore[team] = {"player": g[f"{team}_player"], "innings": per, "R": g[f"{team}_score"],
                           "H": sum(c["hits"] for c in team_rows)}

    box = {}
    for team in ("away", "home"):
        lines = []
        for c in (c for c in chars if c["team"] == team):
            entry = {"char": c["char"], "roster_loc": c["roster_loc"], "captain": bool(c["captain"]),
                     "rbi": c["rbi"], "batting": _bat([c], w)}
            if c["was_pitcher"] or c["outs_pitched"]:
                entry["pitching"] = _pit([c], lg, g["innings_selected"] or 9)
            lines.append(entry)
        box[team] = lines

    wps, end_wp, plays, baserunning = _plays(g, events, b, contacts_by_ev, runners_by_ev)
    # the landing model's shift for whoever was in the field, keyed by fielding team
    offsets = {t: ctx.fielding.get(fielder_kind(g, t), {}).get("offset", 0.0) for t in ("away", "home")}
    attach_odds(g, plays, contacts_by_ev, b, offsets)
    fences = bs.fences if bs else {}
    for p in plays:
        if p["outcome"] == "HR":
            p["homer"] = homer_flight(contacts_by_ev.get(p["event_num"]), g["stadium"], fences)
    # The series ends where the last event left the game; a quit game's jump from there
    # to its result is the `quit` step, kept out of the series (so out of excitement).
    wp_series = [{"event_num": e["event_num"], "inning": e["inning"], "half": e["half"], "home_wp": p}
                 for e, p in zip(events, wps)]
    wp_series.append({"event_num": None, "inning": n_innings, "half": 1, "home_wp": end_wp})
    quit_step = None
    if g["quitter"]:
        quit_step = {"team": g["quitter"], "from": end_wp, "to": final_wp(g), "wpa_home": final_wp(g) - end_wp}
    top = sorted(plays, key=lambda p: abs(p["wpa_home"]), reverse=True)[:5]

    # landing_y and velocity_* feed the one-play arc. x and z alone put a caught ball on the grass.
    raw_contacts = [dict(r) for r in conn.execute(
        "SELECT c.event_num, e.inning, e.half, e.batting_team, e.batter_char, e.pitcher_char, "
        "e.pa_outcome, e.runs_on_play, c.contact_type, c.swing_type, "
        "c.ball_power, c.vert_angle, c.landing_x, c.landing_y, c.landing_z, "
        "c.velocity_x, c.velocity_y, c.velocity_z, c.max_height, c.hang_time, c.contact_quality "
        "FROM contacts c JOIN events e USING (game_id, event_num) "
        "WHERE c.game_id = ? AND e.pa_end = 1 ORDER BY c.event_num", (game_id,))]
    play_wpa_by_ev = {p["event_num"]: (p["wpa_home"], p["wpa_mine"]) for p in plays}
    xba_by_ev = {p["event_num"]: p["odds"]["xba"] for p in plays if p.get("odds") and p["odds"]["xba"] is not None}
    how_by_ev = {p["event_num"]: p["how"] for p in plays}
    contacts = []
    for c in raw_contacts:
        dist = (math.hypot(c["landing_x"], c["landing_z"])
                if c.get("landing_x") is not None and c.get("landing_z") is not None else None)
        cell = xba_lookup(b, c.get("contact_type"), c.get("ball_power"), c.get("vert_angle"))
        wpa_h, wpa_m = play_wpa_by_ev.get(c["event_num"], (0.0, None))
        contacts.append({
            **c,
            "launch_angle": launch_deg(c["vert_angle"]) if c.get("vert_angle") is not None else None,
            "distance": dist,
            "xba": xba_by_ev.get(c["event_num"], cell["h_rate"] if cell else None),
            "wpa_home": wpa_h,
            "wpa_mine": wpa_m,
            "label": (how_by_ev.get(c["event_num"]) or {}).get("label"),
            "bb_type": (how_by_ev.get(c["event_num"]) or {}).get("flight"),
        })

    out = {
        "game": _game_summary(g),
        "linescore": linescore,
        "box": box,
        "wp": wp_series,
        "top_plays": top,
        "plays": plays,
        "baserunning": baserunning,
        "quit": quit_step,
        "wpa_leaders": _wpa_leaders(plays, baserunning),
        "contacts": contacts,
        "innings": _build_innings(plays, events),
        "scorecard": _build_scorecard(chars, plays),
        "mound": _mound(events),
        "pitch_line": _pitch_line(events, contacts_by_ev),
        "baseline": _baseline_label(b, key[1]),
        "fence": fences.get(g["stadium"]),
    }
    out["fielding"] = _game_fielding(conn, game_id, fielding_credits(events, contacts_by_ev, runners_by_ev, b), plays)
    out["story"] = game_story(out)
    return _round(out, 4)


GAME_FIELDING_KEYS = ("balls", "hits_saved", "range_runs", "arm_runs", "dp_runs", "runs", "errors", "misplays",
                      "kills", "dps")


def _game_fielding(conn: sqlite3.Connection, game_id: int, rows: list[dict], plays: list[dict]) -> dict:
    """Each side's defense in one game: team totals, every fielder who played a ball, and
    the best and worst plays (any kind) with their description."""
    by_ev = {p["event_num"]: p for p in plays}
    teams, fielders = {}, []
    for t in ("away", "home"):
        batters: dict[tuple[str, str], int] = defaultdict(int)
        for r in conn.execute("SELECT char, position, batters FROM char_positions WHERE game_id = ? AND team = ?",
                              (game_id, t)):
            batters[r["char"], r["position"]] += r["batters"]
        mine = []
        for (char, pos), x in fielding_tally([r for r in rows if r["team"] == t], dict(batters)).items():
            if x["balls"] or x["arm_chances"] or x["dp_chances"]:
                runs = x["range_runs"] + x["arm_runs"] + x["dp_runs"]
                mine.append({"team": t, "char": char, "pos": pos, "batters": x["batters"], "arm_chances": x["arm_chances"],
                             "dp_chances": x["dp_chances"], **{k: x[k] for k in GAME_FIELDING_KEYS if k != "runs"},
                             "runs": runs})
        mine.sort(key=lambda f: -f["runs"])
        fielders += mine
        teams[t] = {k: sum(f[k] for f in mine) for k in GAME_FIELDING_KEYS}

    def play(r: dict | None) -> dict | None:
        if not r:
            return None
        p = by_ev.get(r["event_num"]) or {}
        return {**r, "inning": p.get("inning"), "half": p.get("half"), "description": p.get("description")}

    ranked = sorted(rows, key=lambda r: r["runs"])
    return {"teams": teams, "fielders": fielders,
            "best_play": play(ranked[-1] if ranked and ranked[-1]["runs"] > 0 else None),
            "worst_play": play(ranked[0] if ranked and ranked[0]["runs"] < 0 else None)}


def _baseline_label(b: Baselines | None, kind: str) -> dict:
    """What a game was measured against. `scoring` is there once your games against this
    kind of opponent set the level; without any, the pool's own scoring was used."""
    if not b:
        return {"label": "default MLB-style weights (run `rio sync-community`)", "games": 0, "opponent": kind}
    scoring = b.pool.get("scoring")
    return {"label": b.pool["label"], "games": b.pool["games"], "weights": b.weights.source, "opponent": kind,
            "scoring": scoring and {**scoring, "label": f"your games vs {OPPONENT_NAMES[kind]}"}}


def pool_summary(bs: BaselineSet | None) -> list[dict]:
    """The baseline pools and which of your rule sets use each one."""
    if not bs:
        return []
    return [{"key": k, "label": b.pool["label"], "games": b.pool["games"], "tag_set": b.pool["tag_set"],
             "default": k == bs.default, "used_by": sorted(int(t) for t, v in bs.tag_sets.items() if v == k)}
            for k, b in bs.pools.items()]


def latest(conn: sqlite3.Connection, bs: BaselineSet | None) -> dict | None:
    row = conn.execute("SELECT game_id FROM games ORDER BY start_ts DESC, game_id DESC LIMIT 1").fetchone()
    return game_detail(conn, row["game_id"], bs) if row else None


def _char_rows(conn: sqlite3.Connection, *, side: str | None, char: str | None = None) -> list[dict]:
    sql = ("SELECT cg.*, g.start_ts, g.innings_selected, g.stadium, g.tag_set_id, g.away_player, g.home_player "
           "FROM char_games cg JOIN games g USING (game_id) WHERE 1=1" + _side_sql(side, "cg.team"))
    args: list = []
    if char:
        sql += " AND cg.char = ?"
        args.append(char)
    return [dict(r) for r in conn.execute(sql + " ORDER BY g.start_ts", args)]


def _blend(counts: dict, prior: dict | None, n: float, size: str) -> dict:
    """`counts` plus `n` of `size` (PA or outs) worth of `prior`'s counts, in its proportions."""
    if not prior or not prior.get(size):
        return counts
    f = n / prior[size]
    return {k: v + f * (prior.get(k) or 0) for k, v in counts.items()}


def _league(rows: list[dict], pa: int, runs: int, b: Baselines | None) -> dict:
    """League context for rate stats: every plate appearance in your games under one rule
    set and kind of opponent (CPU or human), both teams, so 100 wRC+ is the average hitter
    you play with. Blended with LEAGUE_PRIOR_PA / _OUTS of the pool's league. The pool's
    run values set the shape of the wOBA weights; their scale puts this league's wOBA on
    its OBP, and runs per PA, ERA and the FIP constant come from these games too. Park
    factors and FIP's weights stay the pool's (they need its sample)."""
    w0 = _weights(b)
    lg = b.league if b else {}
    counts = _blend(box_batting_counts(rows), lg.get("batting"), LEAGUE_PRIOR_PA, "PA")
    raw = batting_line(counts, replace(w0, scale=1.0))
    scale = raw["OBP"] / raw["wOBA"] if raw["wOBA"] and raw["OBP"] else w0.scale
    weights = replace(w0, scale=scale)
    pit = _blend(box_pitching_counts([r for r in rows if r["outs_pitched"]]), lg.get("pitching"),
                 LEAGUE_PRIOR_OUTS, "outs")
    fip_w = fip_weights(b)
    fip_const = fip_constant(pit, fip_w)
    r_per_pa = (runs + LEAGUE_PRIOR_PA * lg["R_per_PA"]) / (pa + LEAGUE_PRIOR_PA) if lg.get("R_per_PA") \
        else runs / pa if pa else None
    return {"bat": batting_line(counts, weights), "pit": pitching_line(pit, fip_const, fip_weights=fip_w),
            "weights": weights, "scale": scale, "r_per_pa": r_per_pa,
            "parks": b.park_factors if b else {}, "fip_const": fip_const, "fip_weights": fip_w}


_LOCAL: dict = {}


def _local(conn: sqlite3.Connection, bs: BaselineSet | None) -> dict:
    """Your games' side of the baselines, rebuilt when a game is ingested or the loaded
    baselines are replaced. The cache is keyed on `bs` itself, the set as loaded: the
    calibrated copy it holds is never passed back in, so nothing is calibrated twice."""
    global _LOCAL
    db = conn.execute("PRAGMA database_list").fetchone()["file"]
    sig = (db, *conn.execute("SELECT COUNT(*), MAX(start_ts), SUM(n_events) FROM games").fetchone())
    snapshot = _LOCAL
    if snapshot.get("sig") != sig or snapshot.get("src") is not bs:
        snapshot = {"sig": sig, "src": bs, **_build_local(conn, bs)}
        # In-flight requests may still be reading the previous snapshot.
        _LOCAL = snapshot
    return snapshot


def _build_local(conn: sqlite3.Connection, bs: BaselineSet | None) -> dict:
    """For each bucket (_bucket) you've played in: its pool with the scoring calibrated to
    those games (baselines.calibrate), and its league context (_league)."""
    games = {r["game_id"]: dict(r) for r in conn.execute("SELECT * FROM games")}
    events: dict[tuple, list[tuple[dict, list[dict]]]] = defaultdict(list)
    by_game: dict[int, list[dict]] = defaultdict(list)
    for r in conn.execute("SELECT * FROM events ORDER BY game_id, event_num"):
        by_game[r["game_id"]].append(dict(r))
    for gid, evs in by_game.items():
        if gid in games:
            events[_bucket(bs, games[gid])].append((games[gid], evs))
    rows: dict = defaultdict(list)
    for r in _char_rows(conn, side=None):
        rows[_bucket(bs, r)].append(r)
    pools, leagues = {}, {}
    for k, gs in events.items():
        evs = [e for _, es in gs for e in es]
        pool = bs.pools[k[0]] if bs else None
        leagues[k] = _league(rows[k], sum(e["pa_end"] for e in evs), sum(e["runs_on_play"] or 0 for e in evs), pool)
        if pool:
            pools[k] = calibrate(pool, *scoring(gs))
    return {"pools": pools, "leagues": leagues, "fielding": _fielding(conn, bs, games)}


def _landing_balls(conn: sqlite3.Connection, bs: BaselineSet | None, games: dict[int, dict]) -> list[dict]:
    """Your balls in play (no bunts) with their landing-model hit chance from their own
    game's pool, and who was fielding: {game_id, p, hit, fielder, team}. Only balls the
    landing model covers."""
    out = []
    if not bs or not any(b.landing for b in bs.pools.values()):
        return out
    rows = conn.execute(
        "SELECT c.*, e.pa_outcome, e.batting_team, e.swing FROM contacts c JOIN events e USING (game_id, event_num) "
        f"WHERE e.pa_end = 1 AND e.pa_outcome IN ({', '.join('?' * len(BALLS_IN_PLAY))})", sorted(BALLS_IN_PLAY))
    for r in map(dict, rows):
        g = games.get(r["game_id"])
        if not g or (r["swing_type"] or r["swing"]) in ("None", "Bunt"):
            continue
        b = bs.pools[bs.key_for(g["tag_set_id"])]
        cell = landing_cell(b.landing, b.landing_meta, r,
                            xba_lookup(b, r["contact_type"], r["ball_power"], r["vert_angle"]))
        if cell:
            fielding = _other(r["batting_team"])
            out.append({"game_id": r["game_id"], "p": cell["h_rate"], "hit": r["pa_outcome"] in HITS,
                        "fielder": fielder_kind(g, fielding), "team": fielding})
    return out


def _fielding(conn: sqlite3.Connection, bs: BaselineSet | None, games: dict[int, dict]) -> dict[str, dict]:
    """The landing model's logit offset for each kind of fielder (fielder_kind), fit on
    your balls in play against each game's own pool with a normal(0, FIELDING_PRIOR_SD)
    prior, so few balls leave it near 0: "lucky" then means lucky against the defense
    actually on the field. Empty without a landing table."""
    by: dict[str, list[tuple[float, int]]] = defaultdict(list)
    for ball in _landing_balls(conn, bs, games):
        by[ball["fielder"]].append((ball["p"], int(ball["hit"])))
    return {k: {"offset": logit_offset(v, FIELDING_PRIOR_SD), "balls": len(v)} for k, v in by.items()}


WP_CHECK_CLIP = 1e-4  # log loss clips win probability to [this, 1 - this]


def wp_check(conn: sqlite3.Connection, bs: BaselineSet | None) -> dict:
    """An out-of-sample check of win probability. Each of your games, oldest first, is
    scored with the calibration built only from the games before it in its bucket
    (calibrated) and with the uncalibrated pool: every pre-event home win probability
    against the result (home win = 1, loss = 0), as Brier score and log loss. Tied games
    are left out. A bucket's first game has nothing before it, so the two agree there."""
    games = [dict(r) for r in conn.execute("SELECT * FROM games ORDER BY start_ts, game_id")]
    by_game: dict[int, list[dict]] = defaultdict(list)
    for r in conn.execute("SELECT * FROM events ORDER BY game_id, event_num"):
        by_game[r["game_id"]].append(dict(r))
    seen: dict[tuple, list[tuple[dict, list[dict]]]] = defaultdict(list)
    rows, ties = [], 0
    tot = {"events": 0, "brier_cal": 0.0, "brier_pool": 0.0, "logloss_cal": 0.0, "logloss_pool": 0.0}

    def scores(wps: list[float], y: float) -> tuple[float, float]:
        brier = sum((p - y) ** 2 for p in wps)
        clip = [min(1 - WP_CHECK_CLIP, max(WP_CHECK_CLIP, p)) for p in wps]
        return brier, -sum(math.log(p if y else 1 - p) for p in clip)

    for g in games:
        events = by_game.get(g["game_id"], [])
        key = _bucket(bs, g)
        prior = seen[key]
        seen[key] = prior + [(g, events)]
        if not events:
            continue
        if g["home_score"] == g["away_score"]:
            ties += 1
            continue
        pool = bs.pools[key[0]] if bs else Baselines(pool={"label": "default run distribution", "games": 0})
        cal = calibrate(pool, *scoring(prior))
        y = 1.0 if g["home_score"] > g["away_score"] else 0.0
        b_cal, l_cal = scores(_plays(g, events, cal)[0], y)
        b_pool, l_pool = scores(_plays(g, events, pool)[0], y)
        n = len(events)
        for k, v in (("events", n), ("brier_cal", b_cal), ("brier_pool", b_pool),
                     ("logloss_cal", l_cal), ("logloss_pool", l_pool)):
            tot[k] += v
        rows.append({
            "game_id": g["game_id"], "date": _iso(g["start_ts"]), "opponent": key[1], "pool": key[0],
            "prior_games": len(prior), "events": n, "home_won": bool(y),
            "brier_cal": b_cal / n, "brier_pool": b_pool / n, "logloss_cal": l_cal / n, "logloss_pool": l_pool / n,
            "cum_brier_cal": tot["brier_cal"] / tot["events"], "cum_brier_pool": tot["brier_pool"] / tot["events"],
        })
    n = tot["events"]
    totals = {"games": len(rows), "events": n, "ties_left_out": ties,
              **{k: (v / n if n else None) for k, v in tot.items() if k != "events"}}
    return _round({"games": rows, "totals": totals, "baseline": bs.main.pool["label"] if bs else None}, 4)


# Landing bins for a table trained on your games alone (`rio xba-check` without a pool
# landing table): a few hundred balls only fill wide bins, so spray is just left/right.
LOCAL_LANDING_META = {"spray_bin": 90.0, "spray_limit": 45.0, "dist_bin": 10.0, "hang_edges": [30, 60, 100, 160, 200]}
XBA_MODELS = ("cell", "landing", "landing+fielding")


def _minus(total: dict[str, list[int]], parts: list[dict[str, list[int]]]) -> dict[str, list[int]]:
    out = {k: list(v) for k, v in total.items()}
    for part in parts:
        for k, v in part.items():
            out[k] = [a - b for a, b in zip(out[k], v)]
    return out


def xba_check(conn: sqlite3.Connection, bs: BaselineSet | None) -> dict:
    """Leave-one-game-out check of the landing model on your balls in play (no bunts,
    with an xBA cell): AUC and Brier for the xBA cells, the landing model, and the
    landing model shifted for who was fielding (offsets fit on the other games). With
    the pool's landing table the model is the pool's; without one each game's table is
    built from your other games in LOCAL_LANDING_META bins (and each fold's offsets from
    tables leaving out both games). Then the season's callouts and luck ledger (hits vs
    summed xBA on trusted balls, z as in story.luck) under each model."""
    games = {r["game_id"]: dict(r) for r in conn.execute("SELECT * FROM games")}
    balls, others = [], []
    for gid, g in games.items():
        d = game_detail(conn, gid, bs)
        b = _pick(bs, g["tag_set_id"])
        rates = char_rates(b)
        contacts = {r["event_num"]: dict(r) for r in conn.execute("SELECT * FROM contacts WHERE game_id = ?", (gid,))}
        for p in d["plays"]:
            c = contacts.get(p["event_num"])
            side = "mine" if p["batting_team"] == g["my_side"] else "opp"
            cell = (xba_lookup(b, c.get("contact_type"), c.get("ball_power"), c.get("vert_angle"))
                    if c and p["outcome"] in BALLS_IN_PLAY and not p["how"]["bunt"] else None)
            if not cell:
                others.append((side, (p["odds"] or {}).get("kind")))
                continue
            fielding = _other(p["batting_team"])
            balls.append({"game_id": gid, "play": p, "contact": {**c, "pa_outcome": p["outcome"]}, "cell": cell,
                          "hit": int(p["outcome"] in HITS), "side": side, "b": b, "rates": rates.get(p["batter"]),
                          "fielder": fielder_kind(g, fielding)})
    pooled = bool(balls) and all(x["b"].landing for x in balls)
    meta = None if pooled else LOCAL_LANDING_META
    per_game = {gid: landing_table([x["contact"] for x in balls if x["game_id"] == gid], meta) for gid in games} \
        if not pooled else {}
    total = landing_table([x["contact"] for x in balls], meta) if not pooled else {}

    def land(x, leave_out):
        if pooled:
            return landing_cell(x["b"].landing, x["b"].landing_meta, x["contact"], x["cell"])
        return landing_cell(_minus(total, [per_game[g] for g in leave_out]), meta, x["contact"], x["cell"])

    preds: dict[str, list[tuple[dict, dict]]] = {m: [] for m in XBA_MODELS}
    offsets_seen: dict[str, list[float]] = defaultdict(list)
    for gid in games:
        fold = [x for x in balls if x["game_id"] == gid]
        if not fold:
            continue
        fit: dict[str, list[tuple[float, int]]] = defaultdict(list)
        for x in balls:
            if x["game_id"] != gid:
                cell = land(x, {gid, x["game_id"]})
                if cell:
                    fit[x["fielder"]].append((cell["h_rate"], x["hit"]))
        offsets = {k: logit_offset(v, FIELDING_PRIOR_SD) for k, v in fit.items()}
        for k, v in offsets.items():
            offsets_seen[k].append(v)
        for x in fold:
            landed = land(x, {gid})
            x["landed"] = bool(landed)
            preds["cell"].append((x, x["cell"]))
            preds["landing"].append((x, landed or x["cell"]))
            preds["landing+fielding"].append((x, shift(landed or x["cell"], offsets.get(x["fielder"], 0.0))))

    models, luck, callouts = [], [], []
    for m, rows in preds.items():
        pairs = [(c["h_rate"], x["hit"]) for x, c in rows]
        models.append({"model": m, "balls": len(pairs), "auc": auc(pairs),
                       "brier": sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else None,
                       "landing_share": (sum(x["landed"] for x, _ in rows) / len(rows) if rows and m != "cell"
                                         else 0.0)})
        for side in SIDES:
            mine = [(c["h_rate"], x["hit"]) for x, c in rows if x["side"] == side and c["n"] >= MIN_CELL_N]
            xh, hits = sum(p for p, _ in mine), sum(y for _, y in mine)
            sd = math.sqrt(sum(p * (1 - p) for p, _ in mine))
            diff = hits - xh
            luck.append({"model": m, "side": side, "balls": len(mine), "hits": hits, "expected": xh,
                         "z": math.copysign(max(0.0, abs(diff) - 0.5), diff) / sd if sd else None})
        n: Counter = Counter()
        for x, c in rows:
            kind = (play_odds(x["play"], c, x["rates"]) or {}).get("kind")
            if kind:
                n[kind, x["side"]] += 1
        for side, kind in others:
            if kind:
                n[kind, side] += 1
        callouts.append({"model": m, **{f"{k}_{s}": n[k, s] for k in ("lucky", "robbed", "long_shot", "fooled")
                                         for s in SIDES}})
    return _round({
        "training": "pool landing table" if pooled else "your other games (LOCAL_LANDING_META bins), per fold",
        "balls": len(balls), "games": len(games),
        "offsets": {k: sum(v) / len(v) for k, v in offsets_seen.items()},
        "rows": models, "luck": luck, "callouts": callouts,
    }, 4)


class _Context:
    """Baselines and league context for each bucket (_bucket), computed once per query.
    `bs` is the set as loaded. A bucket you have no games in uses the community pool as it
    is: its league, and its own scoring."""

    def __init__(self, conn: sqlite3.Connection, bs: BaselineSet | None):
        self.conn, self.bs = conn, bs
        self._local = _local(conn, bs)

    def key(self, g: dict) -> tuple[str | None, str]:
        return _bucket(self.bs, g)

    def b(self, key) -> Baselines | None:
        return self._local["pools"].get(key) or (self.bs.pools[key[0]] if self.bs else None)

    def league(self, key) -> dict:
        return self._local["leagues"].get(key) or _league([], 0, 0, self.b(key))

    @property
    def fielding(self) -> dict[str, dict]:
        return self._local["fielding"]


def _expected_by_char(conn: sqlite3.Connection, bs: BaselineSet | None, *, side: str | None,
                      char: str | None = None) -> dict[str, tuple[float, float]]:
    """Expected hits and total bases on balls in play, from community xBA/xSLG cells."""
    if not bs or not any(b.xba for b in bs.pools.values()):
        return {}
    out: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for r in _contact_rows(conn, side=side, char=char):
        cell = xba_lookup(_pick(bs, r["tag_set_id"]), r["contact_type"], r["ball_power"], r["vert_angle"])
        h = cell["h_rate"] if cell else float(r["pa_outcome"] in HITS)
        tb = cell["tb_rate"] if cell else float(TOTAL_BASES.get(r["pa_outcome"], 0))
        out[r["batter_char"]][0] += h
        out[r["batter_char"]][1] += tb
    return {k: (v[0], v[1]) for k, v in out.items()}


def _wpa_by_char(conn: sqlite3.Connection, ctx: _Context, *, side: str | None,
                 char: str | None = None) -> dict[str, list[float]]:
    """Summed WPA per character: [as batter, as pitcher, as baserunner], each game in its
    own rule set. Pitchers are charged with baserunning too (see _wpa_leaders)."""
    out: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    games = {r["game_id"]: dict(r) for r in conn.execute("SELECT * FROM games")}
    by_game: dict[int, list[dict]] = defaultdict(list)
    for r in conn.execute("SELECT * FROM events ORDER BY game_id, event_num"):
        by_game[r["game_id"]].append(dict(r))
    runners: dict[int, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in conn.execute("SELECT * FROM runners"):
        runners[r["game_id"]][r["event_num"]].append(dict(r))
    for gid, events in by_game.items():
        g = games.get(gid)
        if not g:
            continue
        _, _, plays, baserunning = _plays(g, events, ctx.b(ctx.key(g)), runners_by_ev=runners[gid])
        for p in plays + baserunning:
            credit = _batting_credit(p)
            batting = _on_side(side, p["batting_team"], g["my_side"])
            if p.get("kind") == "baserunning":
                for who, share in _running_credits(p):
                    if batting and char in (None, who):
                        out[who][2] += share
            elif batting and char in (None, p["batter"]):
                out[p["batter"]][0] += credit
            if _on_side(side, _other(p["batting_team"]), g["my_side"]) and char in (None, p["pitcher"]):
                out[p["pitcher"]][1] -= credit
    return out


def _park_factor(rows: list[dict], lg: dict) -> tuple[float, int]:
    pa_by_park: dict[str, int] = defaultdict(int)
    for r in rows:
        pa_by_park[r["stadium"]] += r["at_bats"] + r["walks_bb"] + r["walks_hbp"] + r["sac_flys"]
    total = sum(pa_by_park.values())
    pf = sum(n * lg["parks"].get(p, 1.0) for p, n in pa_by_park.items()) / total if total else 1.0
    return pf, total


def _char_summary(char: str, rows: list[dict], ctx: _Context,
                  expected: tuple[float, float] | None = None, wpa: list[float] | None = None) -> dict:
    groups: dict = defaultdict(list)
    for r in rows:
        groups[ctx.key(r)].append(r)
    parts = []
    for key, grows in groups.items():
        b, lg = ctx.b(key), ctx.league(key)
        gbat = _bat(grows, lg["weights"])
        pf, pa = _park_factor(grows, lg)
        cx = dict(lg_woba=lg["bat"].get("wOBA"), woba_scale=lg["scale"], lg_r_per_pa=lg["r_per_pa"], park_factor=pf)
        pit_rows = [r for r in grows if r["outs_pitched"]]
        parts.append({
            "b": b, "lg": lg, "pa": pa, "ab": gbat["AB"], "outs": sum(r["outs_pitched"] for r in pit_rows),
            "pf": pf, "wOBA": gbat["wOBA"], "wRC_plus": wrc_plus(gbat["wOBA"], gbat["PA"], **cx),
            "FIP": _pit(pit_rows, lg)["FIP"] if pit_rows else None,
        })

    def mix(field, weight):
        return _wmean((p[field], p[weight]) for p in parts)

    def mix_lg(kind, stat, weight):
        return _wmean((p["lg"][kind].get(stat), p[weight]) for p in parts)

    bat = _bat(rows, None)
    bat["wOBA"] = mix("wOBA", "pa")
    bat["wRC_plus"] = mix("wRC_plus", "pa")
    pf = mix("pf", "pa") or 1.0
    bat["xBA"] = expected[0] / bat["AB"] if expected and bat["AB"] else None
    bat["xSLG"] = expected[1] / bat["AB"] if expected and bat["AB"] else None
    pit_rows = [r for r in rows if r["outs_pitched"]]
    pit = _pit(pit_rows, None) if pit_rows else None
    if pit:
        pit["FIP"] = mix("FIP", "outs")
    reg_woba = shrink(bat["wOBA"], bat["PA"], mix_lg("bat", "wOBA", "pa"), SHRINK_PA)
    lg_hr = _wmean((p["lg"]["bat"]["HR"] / p["lg"]["bat"]["PA"] if p["lg"]["bat"]["PA"] else None, p["pa"])
                   for p in parts)
    main = max(parts, key=lambda p: (p["pa"], p["outs"]))
    lc = main["b"].league.get("chars", {}).get(char) if main["b"] else None
    return {
        "char": char,
        "games": len({r["game_id"] for r in rows}),
        "park_factor": pf,
        "batting": bat,
        "wOBA_regressed": reg_woba,
        "regressed": {
            "AVG": shrink(bat["AVG"], bat["AB"], mix_lg("bat", "AVG", "ab"), SHRINK_PA),
            "OBP": shrink(bat["OBP"], bat["PA"], mix_lg("bat", "OBP", "pa"), SHRINK_PA),
            "wOBA": reg_woba,
            # wRC+ is linear in wOBA, so regressing wOBA toward league is regressing
            # wRC+ toward the league hitter's wRC+ in these parks.
            "wRC_plus": shrink(bat["wRC_plus"], bat["PA"], 100 * (2 - pf), SHRINK_PA),
            "ERA": shrink(pit["ERA"], pit["outs"], mix_lg("pit", "ERA", "outs"), SHRINK_OUTS) if pit else None,
            "HR_rate": shrink(bat["HR"] / bat["PA"] if bat["PA"] else None, bat["PA"], lg_hr, SHRINK_PA),
        },
        # The league these are measured against: your games, both teams (see _league).
        "lg": {"wOBA": mix_lg("bat", "wOBA", "pa"), "OBP": mix_lg("bat", "OBP", "pa"), "HR_rate": lg_hr,
               "ERA": mix_lg("pit", "ERA", "outs") if pit else None},
        "pitching": pit,
        "wpa": {"batting": wpa[0] if wpa else 0.0, "pitching": wpa[1] if wpa else 0.0,
                "baserunning": wpa[2] if wpa else 0.0},
        "league": {"batting": lc["batting"], "pitching": lc["pitching"]} if lc else None,
    }


def characters(conn: sqlite3.Connection, bs: BaselineSet | None, *, side: str | None = None) -> list[dict]:
    by_char: dict[str, list[dict]] = defaultdict(list)
    for r in _char_rows(conn, side=side):
        by_char[r["char"]].append(r)
    ctx = _Context(conn, bs)
    exp = _expected_by_char(conn, bs, side=side)
    wpa = _wpa_by_char(conn, ctx, side=side)
    out = [_char_summary(c, rows, ctx, exp.get(c), wpa.get(c)) for c, rows in by_char.items()]
    fld: dict[str, float] = defaultdict(float)
    for r in _fielding_rows(conn, ctx, bs, side=side)[0]:
        fld[r["char"]] += r["runs"]
    for c in out:
        c["form"] = _form(by_char[c["char"]])
        c["fielding_runs"] = fld.get(c["char"])
    out.sort(key=lambda c: -(c["batting"]["PA"] or 0))
    return _round(out)


FORM_GAMES = 8


def _form(rows: list[dict]) -> list[dict]:
    """The last few box-score lines, oldest first (rows come sorted by start time)."""
    return [{"game_id": r["game_id"], "date": _iso(r["start_ts"]), "AB": r["at_bats"], "H": r["hits"],
             "HR": r["homeruns"], "RBI": r["rbi"], "K": r["strikeouts"], "outs": r["outs_pitched"],
             "ER": r["earned_runs"], "pK": r["strikeouts_pitched"]}
            for r in rows[-FORM_GAMES:]]


def _char_splits_and_matchups(conn: sqlite3.Connection, name: str, *, side: str | None) -> tuple[list[dict], list[dict]]:
    events = [dict(r) for r in conn.execute(
        "SELECT e.* FROM events e JOIN games g USING (game_id) "
        "WHERE e.pa_end = 1 AND e.batter_char = ?" + _side_sql(side, "e.batting_team"),
        (name,),
    )]
    by_pit: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        if e["pitcher_char"]:
            by_pit[e["pitcher_char"]].append(e)

    def summarize(evs: list[dict]) -> dict:
        pa = len(evs)
        ab = sum(e["pa_outcome"] not in ("BB", "HBP", "SF", "SH") for e in evs)
        h = sum(e["pa_outcome"] in HITS for e in evs)
        xbh = sum(e["pa_outcome"] in XBH for e in evs)
        hr = sum(e["pa_outcome"] == "HR" for e in evs)
        k = sum(e["pa_outcome"] == "K" for e in evs)
        bb = sum(e["pa_outcome"] in ("BB", "HBP") for e in evs)
        sf = sum(e["pa_outcome"] == "SF" for e in evs)
        rbi = sum(e["rbi"] or 0 for e in evs)  # matches the box score
        tb = sum(TOTAL_BASES.get(e["pa_outcome"], 0) for e in evs)
        avg = h / ab if ab else None
        obp = (h + bb) / (ab + bb + sf) if ab + bb + sf else None
        slg = tb / ab if ab else None
        return {
            "PA": pa, "AB": ab, "H": h, "XBH": xbh, "HR": hr, "K": k, "BB": bb, "RBI": rbi,
            "AVG": avg, "OBP": obp, "SLG": slg,
            "OPS": (obp + slg) if obp is not None and slg is not None else None,
        }

    matchups = [{"pitcher": pit, **summarize(evs)} for pit, evs in by_pit.items()]
    matchups.sort(key=lambda m: (-m["PA"], -(m["OPS"] or 0)))

    buckets = [
        ("Bases empty", [e for e in events if e["base_state_before"] == 0]),
        ("Runners on base", [e for e in events if e["base_state_before"] != 0]),
        ("RISP (2B/3B)", [e for e in events if (e["base_state_before"] & 6) != 0]),
        ("2 outs", [e for e in events if e["outs"] == 2]),
        ("Chemistry on base", [e for e in events if (e["chem_links"] or 0) > 0]),
        ("Star Chance", [e for e in events if e["star_chance"]]),
    ]
    splits = [{"situation": label, **summarize(evs)} for label, evs in buckets if evs]
    return splits, matchups


def character(conn: sqlite3.Connection, bs: BaselineSet | None, name: str, *,
              side: str | None = None) -> dict | None:
    rows = _char_rows(conn, side=side, char=name)
    if not rows:
        return None
    ctx = _Context(conn, bs)
    exp = _expected_by_char(conn, bs, side=side, char=name)
    wpa = _wpa_by_char(conn, ctx, side=side, char=name)
    out = _char_summary(name, rows, ctx, exp.get(name), wpa.get(name))
    out["trend"] = [
        {"game_id": r["game_id"], "date": _iso(r["start_ts"]), "team": r["team"], **{
            k: v for k, v in _bat([r], _weights(ctx.b(ctx.key(r)))).items()
            if k in ("PA", "AB", "H", "HR", "K", "wOBA", "OPS")}}
        for r in rows
    ]
    out["contacts"] = hitting(conn, side=side, char=name, bs=bs)["spray"]
    splits, matchups = _char_splits_and_matchups(conn, name, side=side)
    out["splits"] = splits
    out["matchups"] = matchups
    out["fielding"] = _fielding_rows(conn, ctx, bs, side=side, char=name)[0]
    return _round(out)


def _fielding_credits(conn: sqlite3.Connection, ctx: _Context, *, side: str | None,
                      game_id: int | None = None) -> list[dict]:
    """Fielding credit rows for your games (fielding.credits), each game against its own
    pool; `side` is the fielding team."""
    where, args = ("WHERE game_id = ?", (game_id,)) if game_id is not None else ("", ())
    games = {r["game_id"]: dict(r) for r in conn.execute(f"SELECT * FROM games {where}", args)}
    events: dict[int, list[dict]] = defaultdict(list)
    for r in conn.execute(f"SELECT * FROM events {where} ORDER BY game_id, event_num", args):
        events[r["game_id"]].append(dict(r))
    contacts: dict[int, dict[int, dict]] = defaultdict(dict)
    for r in conn.execute(f"SELECT * FROM contacts {where}", args):
        contacts[r["game_id"]][r["event_num"]] = dict(r)
    runners: dict[int, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in conn.execute(f"SELECT * FROM runners {where}", args):
        runners[r["game_id"]][r["event_num"]].append(dict(r))
    out = []
    for gid, evs in events.items():
        g = games.get(gid)
        if not g:
            continue
        out += [{**r, "game_id": gid} for r in fielding_credits(evs, contacts[gid], runners[gid], ctx.b(ctx.key(g)))
                if _on_side(side, r["team"], g["my_side"])]
    return out


def _position_batters(conn: sqlite3.Connection, *, side: str | None) -> dict[tuple[str, str], int]:
    return {(r["char"], r["position"]): r["n"] for r in conn.execute(
        "SELECT p.char, p.position, SUM(p.batters) AS n FROM char_positions p JOIN games g USING (game_id) "
        "WHERE 1 = 1" + _side_sql(side, "p.team") + " GROUP BY p.char, p.position")}


def _community_fielding(bs: BaselineSet | None) -> dict[str, dict[str, dict]]:
    """The community's rating of each character at each position, from your main pool."""
    main = bs.main if bs else None
    return {char: {pos: fielding_rate(t, None) for pos, t in d.items()}
            for char, d in sorted((main.fielding if main else {}).items())}


def _fielding_rows(conn: sqlite3.Connection, ctx: _Context, bs: BaselineSet | None, *, side: str | None,
                   char: str | None = None) -> tuple[list[dict], dict]:
    """Your fielders by character and position, each regressed toward the community's
    rating of that character there (toward average without one); best first."""
    community = _community_fielding(bs)
    rows = []
    for (c, pos), t in fielding_tally(_fielding_credits(conn, ctx, side=side), _position_batters(conn, side=side)).items():
        if char not in (None, c):
            continue
        com = community.get(c, {}).get(pos)
        rows.append({"char": c, "pos": pos, **fielding_rate(t, com["regressed"] if com else None), "community": com})
    rows.sort(key=lambda r: (r["regressed"]["per100"] is None, -(r["regressed"]["per100"] or 0.0), r["char"]))
    return rows, community


def fielding(conn: sqlite3.Connection, bs: BaselineSet | None, *, side: str | None = "mine") -> dict:
    """Fielding ratings: your fielders (`rows`) and the community grid (`community`:
    char -> pos -> rating). Rates are fielding runs per 100 batters at the position."""
    ctx = _Context(conn, bs)
    rows, community = _fielding_rows(conn, ctx, bs, side=side)
    main = bs.main if bs else None
    return _round({"rows": rows, "community": community, "positions": list(POSITIONS),
                   "notes": findings.fielding_notes(rows, side),
                   "k": {"batters": FIELD_SHRINK_BATTERS, "arm": FIELD_SHRINK_ARM, "balls": FIELD_SHRINK_BALLS},
                   "min_batters": FIELD_MIN_BATTERS, "baseline": main.pool["label"] if main else None})


def _contact_rows(conn: sqlite3.Connection, *, side: str | None, char: str | None) -> list[dict]:
    """Balls that ended a plate appearance, each with `how` it ended (batted.describe)."""
    sql = ("SELECT c.*, e.pa_outcome, e.batter_char, e.batting_team, e.result_of_ab, e.outs_on_play, e.swing, "
           "g.tag_set_id, rb.out_type AS batter_out_type, rb.out_location AS batter_out_location, "
           "rb.result_base AS batter_result_base FROM contacts c "
           "JOIN events e USING (game_id, event_num) JOIN games g USING (game_id) "
           "LEFT JOIN runners rb ON rb.game_id = c.game_id AND rb.event_num = c.event_num AND rb.slot = 'batter' "
           "WHERE e.pa_end = 1" + _side_sql(side, "e.batting_team"))
    args: list = []
    if char:
        sql += " AND e.batter_char = ?"
        args.append(char)
    rows = [dict(r) for r in conn.execute(sql, args)]
    for r in rows:
        batter = {"out_type": r["batter_out_type"], "out_location": r["batter_out_location"],
                  "result_base": r["batter_result_base"]} if r["batter_out_type"] is not None else None
        r["how"] = describe_pa(r["pa_outcome"], r, r, batter)
    return rows


def _rates(rows: list[dict]) -> dict:
    """Hit rates for a set of balls in play. A row's `xba` (set by `hitting`; bunts have
    none) is its contact odds, the community's hit rate for balls struck like it: `xba`
    here is their mean over the `odds_n` balls that have one, `x_hits` their sum, and
    `vs_odds` the hits on those balls minus it. Contact odds don't know where a ball
    landed or who fielded it, so `vs_odds` isn't luck: for that, see `_lab_luck`."""
    n = len(rows)
    dist = [math.hypot(r["landing_x"], r["landing_z"]) for r in rows
            if r["landing_x"] is not None and r["landing_z"] is not None]
    odds = [(r["xba"], r["pa_outcome"] in HITS) for r in rows if r.get("xba") is not None]
    return {
        "n": n,
        "hits": sum(r["pa_outcome"] in HITS for r in rows),
        "hit_rate": sum(r["pa_outcome"] in HITS for r in rows) / n if n else None,
        "xbh_rate": sum(r["pa_outcome"] in XBH for r in rows) / n if n else None,
        "outcomes": {k: sum(r["pa_outcome"] == k for r in rows) for k in ("1B", "2B", "3B", "HR")},
        "avg_distance": sum(dist) / len(dist) if dist else None,
        "avg_power": (sum(r["ball_power"] for r in rows if r["ball_power"] is not None)
                      / max(1, sum(r["ball_power"] is not None for r in rows))) if n else None,
        "odds_n": len(odds),
        "xba": sum(p for p, _ in odds) / len(odds) if odds else None,
        "x_hits": sum(p for p, _ in odds) if odds else None,
        "vs_odds": sum(h - p for p, h in odds) if odds else None,
    }


def _lab_luck(conn: sqlite3.Connection, rows: list[dict], bs: BaselineSet | None) -> dict | None:
    """story.luck over any set of balls, so the lab and the game recaps agree: the same
    balls with the same odds as each one's game page (where it landed and who fielded it,
    when the pool has a landing table). `landing` says whether any ball had that."""
    if not bs:
        return None
    ctx = _Context(conn, bs)
    games = {r["game_id"]: dict(r) for r in conn.execute("SELECT * FROM games")}
    balls, landing = [], False
    for r in rows:
        if r["how"]["bunt"] or r["pa_outcome"] not in BALLS_IN_PLAY:
            continue
        g = games[r["game_id"]]
        offset = ctx.fielding.get(fielder_kind(g, _other(r["batting_team"])), {}).get("offset", 0.0)
        cell, model = ball_cell(ctx.b(ctx.key(g)), r, offset)
        if cell and cell["n"] >= MIN_CELL_N:
            balls.append((cell["h_rate"], r["pa_outcome"] in HITS))
            landing = landing or model == "landing"
    hits, xh = sum(h for _, h in balls), sum(p for p, _ in balls)
    z, verdict = luck_verdict(hits - xh, math.sqrt(sum(p * (1 - p) for p, _ in balls)))
    return {"balls": len(balls), "hits": hits, "xh": xh, "z": z, "verdict": verdict, "landing": landing}


# Bands for the hitting lab: launch angle in degrees (under 10°, 10–20°, ..., 50° and up)
# and ball power (under 120, 120–139, 140–159, 160 and up). Bunts are left out of both.
LAUNCH_BANDS = (10, 20, 30, 40, 50)
POWER_BANDS = (120, 140, 160)
NOTE_MIN_N = 12  # a band or contact group needs this many balls to make a finding
NOTE_GAP = 0.10  # a launch window's hit rate is at least this far above the overall rate
LUCK_WORDS = {None: "Normal luck.", "lucky": "Luckier than normal.", "unlucky": "Unluckier than normal."}


def _bands(rows: list[dict], edges: tuple, value) -> list[dict]:
    bounds = [None, *edges, None]
    out = []
    for lo, hi in pairwise(bounds):
        sel = [r for r in rows if (v := value(r)) is not None and (lo is None or v >= lo) and (hi is None or v < hi)]
        out.append({"lo": lo, "hi": hi, **_rates(sel)})
    return out


def _band_name(b: dict, unit: str = "") -> str:
    if b["lo"] is None:
        return f"under {b['hi']}{unit}"
    if b["hi"] is None:
        return f"{b['lo']}{unit}+"
    return f"{b['lo']}–{b['hi'] - (0 if unit else 1)}{unit}"


def _pct(v: float) -> str:
    return f"{round(v * 100)}%"


def mark_launch_window(overall: dict, angle_mix: list[dict]) -> None:
    """Flag the launch window (`window`): the run of neighbouring angle bands, each with
    NOTE_MIN_N balls and a hit rate NOTE_GAP or more above the overall one, that holds the
    most balls. No band qualifies, no window."""
    for b in angle_mix:
        b["window"] = False
    if not overall["n"] or overall["hit_rate"] is None:
        return
    bar = overall["hit_rate"] + NOTE_GAP
    runs, run = [], []
    for b in angle_mix:
        if b["n"] >= NOTE_MIN_N and b["hit_rate"] >= bar:
            run.append(b)
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    if runs:
        for b in max(runs, key=lambda r: sum(b["n"] for b in r)):
            b["window"] = True


def _sour_share(conn: sqlite3.Connection, side: str) -> float | None:
    """The share of a side's swings (no bunts, as in `hitting`) that came off sour."""
    kinds = [r["contact_type"] or "" for r in _contact_rows(conn, side=side, char=None) if not r["how"]["bunt"]]
    timed = [k for k in kinds if k.startswith(("Sour", "Nice", "Perfect"))]
    return sum(k.startswith("Sour") for k in timed) / len(timed) if timed else None


def lab_notes(overall: dict, power_mix: list[dict], angle_mix: list[dict], contact_mix: list[dict],
              other_sour: tuple[str, float] | None = None, luck: dict | None = None) -> list[dict]:
    """What the hitting lab found, as cards: a hit rate (`stat`), what it's the rate of
    (`caption`) and the counts behind it (`text`). Each needs NOTE_MIN_N balls a side; the
    launch window comes from `mark_launch_window`. `other_sour` is the other side's name
    and sour share, to set this side's against. Only `luck` (`_lab_luck`) may call
    anything luck, and only with a landing table: contact odds alone can't tell."""
    notes = []
    power = [b for b in power_mix if b["n"] >= NOTE_MIN_N]
    if len(power) >= 2:
        best = max(power, key=lambda b: b["hit_rate"])
        worst = min(power, key=lambda b: b["hit_rate"])
        if best["hit_rate"] - worst["hit_rate"] >= 2 * NOTE_GAP:
            notes.append({"key": "power", "stat": _pct(best["hit_rate"]),
                          "caption": f"hits at {_band_name(best)} power",
                          "text": f"{best['hits']} of {best['n']} balls. {_band_name(worst).capitalize()} power: "
                                  f"{_pct(worst['hit_rate'])} ({worst['hits']} of {worst['n']})."})

    win = [b for b in angle_mix if b.get("window")]
    if win:
        n, hits = sum(b["n"] for b in win), sum(b["hits"] for b in win)
        rest = [b for b in angle_mix if not b.get("window")]
        rest_n, rest_h = sum(b["n"] for b in rest), sum(b["hits"] for b in rest)
        span = {"lo": win[0]["lo"], "hi": win[-1]["hi"]}
        text = f"{hits} of {n} balls."
        if rest_n:
            text += f" Every other angle: {_pct(rest_h / rest_n)}."
        homers = sum(b["outcomes"]["HR"] for b in angle_mix)
        top = max(angle_mix, key=lambda b: b["outcomes"]["HR"])
        if homers >= 5 and not top.get("window"):
            text += f" But {top['outcomes']['HR']} of {homers} homers left at {_band_name(top, '°')}."
        notes.append({"key": "angle", "stat": _pct(hits / n), "caption": f"hits launched {_band_name(span, '°')}",
                      "text": text})

    sour = [m for m in contact_mix if (m["contact_type"] or "").startswith("Sour")]
    good = [m for m in contact_mix if (m["contact_type"] or "").startswith(("Nice", "Perfect"))]
    sn, sh = sum(m["n"] for m in sour), sum(m["hits"] for m in sour)
    gn, gh = sum(m["n"] for m in good), sum(m["hits"] for m in good)
    if sn >= NOTE_MIN_N and gn >= NOTE_MIN_N:
        vs = f"; {other_sour[0]}: {_pct(other_sour[1])}" if other_sour else ""
        notes.append({"key": "sour", "stat": _pct(sh / sn), "caption": "hits on sour contact",
                      "text": f"{_pct(sn / (sn + gn))} of swings came off sour ({sn}{vs}). "
                              f"Nice or perfect contact: {_pct(gh / gn)}."})

    if overall.get("vs_odds") is not None and overall["odds_n"] >= 2 * NOTE_MIN_N:
        d, x = overall["vs_odds"], overall["x_hits"]
        why = (f"Allowing for where they landed and who fielded them: {luck['hits']} hits, {luck['xh']:.0f} expected. "
               f"{LUCK_WORDS[luck['verdict']]}" if luck and luck["landing"]
               else "That's contact alone: it doesn't count where they landed or who fielded them.")
        notes.append({"key": "odds", "stat": f"{'+' if d >= 0 else '−'}{abs(round(d))}",
                      "caption": "hits vs contact odds",
                      "text": f"Balls struck like these become {x:.0f} hits in online play; these became "
                              f"{round(x + d)}. {why}"})
    return notes


def _grid(rows: list[dict], bs: BaselineSet | None) -> tuple[list[dict], dict]:
    """Power × vertical-angle cells with your hit rate and the community's expected
    rate for the same balls (each ball looked up by contact type in its own pool)."""
    main = bs.main if bs else None
    meta = dict(main.xba_meta) if main and main.xba_meta else dict(DEFAULT_XBA_META)
    meta["source"] = main.pool["label"] if main and main.xba_meta else None
    cells: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for r in rows:
        if r["ball_power"] is not None and r["vert_angle"] is not None:
            cells[(power_bin(r["ball_power"]), angle_bin(meta, r["vert_angle"]))].append(r)
    grid = []
    for (power, abin), cell_rows in sorted(cells.items()):
        found = [c for c in (xba_lookup(_pick(bs, r["tag_set_id"]), r["contact_type"], r["ball_power"],
                                        r["vert_angle"]) for r in cell_rows) if c]
        lo, hi = angle_bounds(meta, abin)
        grid.append({
            "power": power, "power_hi": power + POWER_BIN, "angle_bin": abin, "angle_lo": lo, "angle_hi": hi,
            **_rates(cell_rows),
            "xba": sum(c["h_rate"] for c in found) / len(found) if found else None,
            "xslg": sum(c["tb_rate"] for c in found) / len(found) if found else None,
            "xba_n": len(found),
        })
    return grid, meta


_PITCH_ORDER = ("Curve", "Charge", "ChangeUp")
_CHARGE_QUALITY = ("Perfect", "Slider")
_PUSH_ORDER = ("Towards Batter", "None", "Away From Batter")
_SLOT_NAMES = ("Leadoff", "Second", "Third", "Cleanup", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth")


def _ended_rates(rows: list[dict]) -> dict:
    """Hit rates for the pitches in `rows` that ended a plate appearance."""
    ended = [r for r in rows if r["pa_end"]]
    n = len(ended)
    hits = sum(r["pa_outcome"] in HITS for r in ended)
    speeds = [r["pitch_speed"] for r in rows if r.get("pitch_speed") is not None]
    return {
        "n": len(rows),
        "ended": n,
        "hits": hits,
        "hr": sum(r["pa_outcome"] == "HR" for r in ended),
        "hit_rate": hits / n if n else None,
        "outcomes": {k: sum(r["pa_outcome"] == k for r in ended) for k in ("1B", "2B", "3B", "HR")},
        "avg_speed": sum(speeds) / len(speeds) if speeds else None,
    }


def pitch_mix(conn: sqlite3.Connection, *, side: str | None, char: str | None) -> dict:
    """Curve, charge and changeup on pitches the bat met (a contact row, fouls included).

    Strikeouts almost never write a contact, so the mix is the ball that was hit, not
    every pitch. The first-pitch count is every plate appearance, contact or not."""
    sql = ("SELECT c.pitch_type, c.charge_type, c.in_zone, c.pitch_speed, c.star_pitch, "
           "e.pa_end, e.pa_outcome FROM contacts c "
           "JOIN events e USING (game_id, event_num) JOIN games g USING (game_id) "
           "WHERE c.pitch_type IS NOT NULL" + _side_sql(side, "e.batting_team"))
    args: list = []
    if char:
        sql += " AND e.batter_char = ?"
        args.append(char)
    rows = [dict(r) for r in conn.execute(sql, args)]
    pa_sql = ("SELECT COUNT(*) n, SUM(e.balls = 0 AND e.strikes = 0) ended "
              "FROM events e JOIN games g USING (game_id) WHERE e.pa_end = 1 AND IFNULL(e.inferred, 0) = 0"
              + _side_sql(side, "e.batting_team"))
    pa_args: list = []
    if char:
        pa_sql += " AND e.batter_char = ?"
        pa_args.append(char)
    pa = conn.execute(pa_sql, pa_args).fetchone()
    groups: dict[str, list] = defaultdict(list)
    for r in rows:
        groups[r["pitch_type"]].append(r)
    types = []
    names = [n for n in _PITCH_ORDER if n in groups] + sorted(k for k in groups if k not in _PITCH_ORDER)
    for name in names:
        sel = groups[name]
        entry = {
            "pitch_type": name,
            **_ended_rates(sel),
            "in_zone": sum(r["in_zone"] == 1 for r in sel),
            "out_zone": sum(r["in_zone"] == 0 for r in sel),
            "stars": sum(bool(r["star_pitch"]) for r in sel),
            "charges": [],
        }
        if name == "Charge":
            by_q: dict[str, list] = defaultdict(list)
            for r in sel:
                q = r["charge_type"] if r["charge_type"] in _CHARGE_QUALITY else None
                if q:
                    by_q[q].append(r)
            entry["charges"] = [{"charge_type": q, **_ended_rates(by_q[q])}
                                for q in _CHARGE_QUALITY if by_q.get(q)]
        types.append(entry)
    return {
        "types": types,
        "stars": sum(t["stars"] for t in types),
        "first_pitch": {"pa": pa["n"] or 0, "ended": pa["ended"] or 0},
    }


def hitting(conn: sqlite3.Connection, *, side: str | None = "mine", char: str | None = None,
            bs: BaselineSet | None = None) -> dict:
    rows = _contact_rows(conn, side=side, char=char)
    for r in rows:  # bunts get no odds (odds.py), and stay out of the xBA cells
        r["xba"] = None if r["how"]["bunt"] else (
            xba_lookup(_pick(bs, r["tag_set_id"]), r["contact_type"], r["ball_power"], r["vert_angle"]) or {}
        ).get("h_rate")
    swung = [r for r in rows if not r["how"]["bunt"]]

    def grouped(key, src=rows) -> list[dict]:
        groups: dict = defaultdict(list)
        for r in src:
            groups[key(r)].append(r)
        return [{"key": k, **_rates(v)} for k, v in sorted(groups.items(), key=lambda kv: str(kv[0]))]

    grid, grid_meta = _grid(swung, bs)  # xBA cells hold no bunts
    spray = [{
        "game_id": r["game_id"], "event_num": r["event_num"], "char": r["batter_char"],
        "x": r["landing_x"], "z": r["landing_z"], "outcome": r["pa_outcome"],
        "label": r["how"]["label"], "bb_type": r["how"]["flight"], "bunt": r["how"]["bunt"],
        "contact_type": r["contact_type"], "swing_type": r["swing_type"], "power": r["ball_power"],
        "launch_angle": launch_deg(r["vert_angle"]) if r.get("vert_angle") is not None else None,
        "distance": (math.hypot(r["landing_x"], r["landing_z"])
                     if r.get("landing_x") is not None and r.get("landing_z") is not None else None),
        "height": r["max_height"], "hang_time": r["hang_time"], "xba": r["xba"],
    } for r in rows]
    # Sour, nice or perfect is about a swing's timing, so bunts are left out here too.
    contact_mix = [{"contact_type": g.pop("key"), **g} for g in grouped(lambda r: r["contact_type"], swung)]
    power_mix = _bands(swung, POWER_BANDS, lambda r: r["ball_power"])
    angle_mix = _bands(swung, LAUNCH_BANDS,
                       lambda r: launch_deg(r["vert_angle"]) if r["vert_angle"] is not None else None)
    overall, swung_rates = _rates(rows), _rates(swung)
    mark_launch_window(swung_rates, angle_mix)
    other = {"mine": "opp", "opp": "mine"}.get(side or "")
    share = _sour_share(conn, other) if other and not char else None
    other_sour = (("opponents" if other == "opp" else "yours"), share) if share is not None else None
    by_char = sorted(({"char": g.pop("key"), **g} for g in grouped(lambda r: r["batter_char"])),
                     key=lambda c: (-c["n"], c["char"]))
    luck = _lab_luck(conn, rows, bs)
    hands = {(r["game_id"], r["event_num"]): r["batting_hand"] for r in conn.execute(
        "SELECT e.game_id, e.event_num, cg.batting_hand FROM events e "
        "JOIN char_games cg ON cg.game_id = e.game_id AND cg.team = e.batting_team "
        "AND cg.roster_loc = e.batter_roster_loc WHERE e.pa_end = 1")}
    push_groups: dict[str, list] = defaultdict(list)
    for r in rows:
        push_groups[r.get("push_pull") or "None"].append(r)
    push_mix = []
    for name in [n for n in _PUSH_ORDER if n in push_groups] + sorted(k for k in push_groups if k not in _PUSH_ORDER):
        sel = push_groups[name]
        land = [r["landing_x"] for r in sel if r.get("landing_x") is not None]
        push_mix.append({"push_pull": name, **_rates(sel),
                         "avg_landing_x": sum(land) / len(land) if land else None})
    bat = [{
        "game_id": r["game_id"], "event_num": r["event_num"], "char": r["batter_char"],
        "outcome": r["pa_outcome"], "label": r["how"]["label"],
        "push_pull": r.get("push_pull"),
        "batting_hand": hands.get((r["game_id"], r["event_num"])),
        "bat_x": r.get("bat_x"), "bat_z": r.get("bat_z"),
        "x": r["landing_x"], "z": r["landing_z"],
        "bunt": r["how"]["bunt"],
        "spot": bat_spot(r.get("contact_absolute"), hands.get((r["game_id"], r["event_num"]))),
        "zone": bat_zone(r.get("contact_type"), hands.get((r["game_id"], r["event_num"]))),
    } for r in rows]
    return _round({
        "contact_mix": contact_mix,
        "swing_mix": [{"swing_type": g.pop("key"), **g} for g in grouped(lambda r: r["swing_type"])],
        # By flight alone (the play-settled type moves outs but never hits), bunts left out.
        "type_mix": [{"bb_type": t, **_rates([r for r in swung if r["how"]["flight"] == t])} for t in BALL_TYPES],
        "power_mix": power_mix,
        "angle_mix": angle_mix,
        "grid": grid,
        "grid_meta": grid_meta,
        "by_char": by_char,
        "notes": lab_notes(overall, power_mix, angle_mix, contact_mix, other_sour, luck),
        "luck": luck,
        "spray": spray,
        "overall": overall,
        "swung": swung_rates,
        "pitch_mix": pitch_mix(conn, side=side, char=char),
        "push_mix": push_mix,
        "bat": bat,
    })


def park_tour(conn: sqlite3.Connection, bs: BaselineSet | None) -> dict:
    """Your record at each stadium, beside the snapshot's park factor. Parks in the
    factor table you haven't played stay in `unplayed` and get no games row."""
    played: dict[str, dict] = {}
    for g in list_games(conn):
        if not g["my_side"] or not g["stadium"]:
            continue
        row = played.setdefault(g["stadium"], {
            "stadium": g["stadium"], "g": 0, "w": 0, "l": 0, "t": 0,
            "scored": 0, "allowed": 0, "tag_sets": set(),
        })
        row["g"] += 1
        row[{"W": "w", "L": "l", "T": "t"}[g["result"]]] += 1
        row["scored"] += g["my_score"]
        row["allowed"] += g["opp_score"]
        row["tag_sets"].add(g["tag_set_id"])

    balls: dict[str, list] = defaultdict(list)
    for r in conn.execute(
        "SELECT g.stadium, e.pa_outcome, c.vert_angle, c.max_height, c.landing_x, c.landing_z "
        "FROM contacts c JOIN events e USING (game_id, event_num) JOIN games g USING (game_id) "
        "WHERE e.pa_end = 1 AND g.my_side IS NOT NULL AND e.batting_team = g.my_side AND g.stadium IS NOT NULL"
    ):
        balls[r["stadium"]].append(dict(r))

    def factor(stadium: str, tag_sets: set) -> float | None:
        if not bs:
            return None
        found = [bs.for_tag_set(t).park_factors.get(stadium) for t in tag_sets]
        found = [f for f in found if f is not None]
        if found:
            return sum(found) / len(found)
        return bs.main.park_factors.get(stadium)

    parks = []
    for stadium, row in played.items():
        sel = balls.get(stadium, [])
        hr = sum(r["pa_outcome"] == "HR" for r in sel)
        flies = []
        for r in sel:
            dist = (math.hypot(r["landing_x"], r["landing_z"])
                    if r["landing_x"] is not None and r["landing_z"] is not None else None)
            launch = launch_deg(r["vert_angle"]) if r["vert_angle"] is not None else None
            if ball_flight(launch, r["max_height"], dist) == "fly ball" and dist is not None:
                flies.append(dist)
        parks.append({
            "stadium": stadium, "g": row["g"], "w": row["w"], "l": row["l"], "t": row["t"],
            "scored": row["scored"], "allowed": row["allowed"],
            "bip": len(sel), "hr": hr, "hr_rate": hr / len(sel) if sel else None,
            "flies": len(flies), "fly_distance": sum(flies) / len(flies) if flies else None,
            "factor": factor(stadium, row["tag_sets"]),
        })
    parks.sort(key=lambda r: (-r["g"], r["stadium"]))
    known = set(played)
    factors = bs.main.park_factors if bs else {}
    unplayed = [{"stadium": s, "factor": factors[s]} for s in sorted(factors) if s not in known]
    label = bs.main.pool["label"] if bs else None
    return _round({"label": label, "parks": parks, "unplayed": unplayed})


def lineup_slots(conn: sqlite3.Connection, *, side: str | None = "mine") -> list[dict]:
    """Season production for each of the nine batting-order spots, and who filled them."""
    sql = ("SELECT e.batter_roster_loc loc, e.batter_char char, e.pa_outcome, e.rbi "
           "FROM events e JOIN games g USING (game_id) WHERE e.pa_end = 1 "
           "AND e.batter_roster_loc IS NOT NULL" + _side_sql(side, "e.batting_team"))
    buckets: dict[int, list] = defaultdict(list)
    for r in conn.execute(sql):
        buckets[r["loc"]].append(dict(r))
    out = []
    for loc in range(9):
        rows = buckets.get(loc, [])
        by_char: dict[str, list] = defaultdict(list)
        for r in rows:
            by_char[r["char"]].append(r)

        def line(sel: list[dict]) -> dict:
            return {
                "pa": len(sel),
                "h": sum(r["pa_outcome"] in HITS for r in sel),
                "hr": sum(r["pa_outcome"] == "HR" for r in sel),
                "rbi": sum(r["rbi"] or 0 for r in sel),
            }

        chars = [{"char": name, **line(sel)} for name, sel in by_char.items()]
        chars.sort(key=lambda c: (-c["pa"], c["char"]))
        out.append({"slot": loc, "place": loc + 1, "name": _SLOT_NAMES[loc], **line(rows), "chars": chars})
    return out


def record(conn: sqlite3.Connection) -> dict:
    games = [g for g in reversed(list_games(conn)) if g["my_side"]]
    counts = Counter(g["result"] for g in games)
    timeline, w, l = [], 0, 0
    for g in games:
        w += g["result"] == "W"
        l += g["result"] == "L"
        timeline.append({"game_id": g["game_id"], "date": g["date"], "opponent": g["opponent"],
                         "stadium": g["stadium"], "result": g["result"],
                         "run_diff": g["my_score"] - g["opp_score"], "wins": w, "losses": l})
    streak = ""
    if games:
        last = games[-1]["result"]
        n = 0
        for g in reversed(games):
            if g["result"] != last:
                break
            n += 1
        streak = f"{last}{n}"
    by_stadium: dict[str, Counter] = defaultdict(Counter)
    for g in games:
        by_stadium[g["stadium"]][g["result"]] += 1
    return {
        "W": counts["W"], "L": counts["L"], "T": counts["T"], "streak": streak,
        "run_diff": sum(t["run_diff"] for t in timeline),
        "timeline": timeline,
        "by_stadium": {s: dict(c) for s, c in by_stadium.items()},
    }


def leaders(conn: sqlite3.Connection, bs: BaselineSet | None, *, stat: str = "wOBA", min_pa: int = 20,
            min_outs: int = 30, side: str | None = None) -> list[dict]:
    """Characters ranked by `stat`. Batting stats need `min_pa` PA, pitching stats
    (and pWPA, WPA as a pitcher) need `min_outs` outs recorded."""
    stat = STAT_ALIASES.get(stat, STAT_ALIASES.get(stat.lower(), stat))
    chars = characters(conn, bs, side=side)

    def pitched(c):
        return c["pitching"] is not None and c["pitching"]["outs"] >= min_outs

    if stat == "WPA":
        pool, key = [c for c in chars if c["batting"]["PA"] >= min_pa], lambda c: c["wpa"]["batting"]
    elif stat == "pWPA":
        pool, key = [c for c in chars if pitched(c)], lambda c: c["wpa"]["pitching"]
    elif stat in PITCHING_STATS:
        pool = [c for c in chars if pitched(c) and c["pitching"][stat] is not None]
        key = lambda c: c["pitching"][stat]  # noqa: E731
    else:
        pool = [c for c in chars if c["batting"]["PA"] >= min_pa and c["batting"].get(stat) is not None]
        key = lambda c: c["batting"][stat]  # noqa: E731
    return sorted(pool, key=key, reverse=stat not in LOWER_IS_BETTER)


def read_only_sql(path: Path, sql: str) -> list[dict]:
    first = sql.lstrip().split(None, 1)[0].lower() if sql.strip() else ""
    if first not in ("select", "with"):
        raise ValueError("only SELECT / WITH queries are allowed")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql)]
    finally:
        conn.close()


PITCHING_SIDE_LABELS = {"mine": "Your pitchers", "opp": "CPU pitchers", None: "All pitchers"}


def _pitch_rows(conn: sqlite3.Connection, bs: BaselineSet | None, *, game_id: int | None = None) -> list[dict]:
    """Every pitch in your games (or one game), in order, each with its label, the pitch
    before it in the plate appearance (`prev`), whose side threw it and, on a pitch that
    ended a PA, its `xba` (pitching.py's module doc). Pickoff throws are left out."""
    sql = ("SELECT e.game_id, e.event_num, e.inning, e.half, e.batting_team, e.batter_roster_loc, "
           "e.pitcher_char, e.strikes, e.outs, e.base_state_before, e.star_chance, e.pitch_type, "
           "e.charge_type, e.star_pitch, e.pitch_speed, e.in_zone, e.contact, e.swing, e.pa_end, e.pa_outcome, "
           "c.contact_type, c.ball_power, c.vert_angle, c.swing_type AS c_swing, "
           "g.tag_set_id, g.my_side, g.away_player, g.home_player FROM events e JOIN games g USING (game_id) "
           "LEFT JOIN contacts c USING (game_id, event_num) "
           "WHERE g.source = 'local' AND e.pitch_type IS NOT NULL")
    args: list = []
    if game_id is not None:
        sql += " AND e.game_id = ?"
        args.append(game_id)
    rows = [dict(r) for r in conn.execute(sql + " ORDER BY e.game_id, e.event_num", args)]
    cells = bool(bs and any(b.xba for b in bs.pools.values()))  # without them xBA is null, strikeouts too
    for r in rows:
        r["label"] = pitch_label(r["pitch_type"], r["charge_type"], r["star_pitch"])
        r["team"] = _other(r["batting_team"])
        r["xba"] = None
        if not r["pa_end"] or not cells:
            continue
        if r["pa_outcome"] == "K":
            r["xba"] = 0.0
        elif r["pa_outcome"] not in PITCH_NOT_AB and r["contact"] and (r["c_swing"] or r["swing"]) not in BUNT_SWINGS:
            cell = xba_lookup(_pick(bs, r["tag_set_id"]), r["contact_type"], r["ball_power"], r["vert_angle"])
            if cell and cell["n"] >= MIN_CELL_N:
                r["xba"] = cell["h_rate"]
    mark_sequence(rows)
    return rows


def _pitching_side(r: dict, side: str | None) -> bool:
    """Whose pitches: yours, or the CPU's (human opponents stay out of the CPU view)."""
    if side == "opp":
        return r["my_side"] is not None and r["team"] != r["my_side"] and r[f"{r['team']}_player"] == CPU
    return _on_side(side, r["team"], r["my_side"])


def pitching(conn: sqlite3.Connection, bs: BaselineSet | None, *, side: str | None = "mine",
             char: str | None = None, game_id: int | None = None, team: str | None = None) -> dict | None:
    """Arsenal and sequencing for one pitcher (pitching.breakdown), plus the pitchers to
    pick from. With `game_id` it's that game only, every pitcher in it (both teams; pick
    one with `team` and `char`, default your starter). Otherwise it's every game, for your
    pitchers or the CPU's (`side`), default the one with most pitches."""
    rows = _pitch_rows(conn, bs, game_id=game_id)
    if game_id is not None:
        g = conn.execute("SELECT my_side FROM games WHERE game_id = ?", (game_id,)).fetchone()
        if not g:
            return None
        my_side = g["my_side"]
        order: dict[tuple[str, str], int] = {}
        for r in rows:
            order.setdefault((r["team"], r["pitcher_char"]), len(order))
        count = Counter((r["team"], r["pitcher_char"]) for r in rows)
        pitchers = [{"char": c, "team": t, "whose": None if my_side is None else "mine" if t == my_side else "opp",
                     "pitches": count[(t, c)]} for (t, c) in order]
        pitchers.sort(key=lambda p: (p["whose"] != "mine", order[(p["team"], p["char"])]))
        pick = next((p for p in pitchers if p["char"] == char and (team is None or p["team"] == team)), None)
        pick = pick or (pitchers[0] if pitchers else None)
        sel = [r for r in rows if pick and (r["team"], r["pitcher_char"]) == (pick["team"], pick["char"])]
        label = None
    else:
        mine = [r for r in rows if _pitching_side(r, side)]
        count = Counter(r["pitcher_char"] for r in mine)
        pitchers = [{"char": c, "team": None, "whose": side, "pitches": n}
                    for c, n in sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))]
        pick = next((p for p in pitchers if p["char"] == char), None) if char else (pitchers[0] if pitchers else None)
        sel = [r for r in mine if pick and r["pitcher_char"] == pick["char"]]
        label = PITCHING_SIDE_LABELS.get(side)
    return _round({
        "game_id": game_id, "side": None if game_id is not None else side, "label": label, "pitchers": pitchers,
        "selected": {"char": pick["char"], "team": pick["team"], "whose": pick["whose"]} if pick and sel else None,
        "breakdown": breakdown(pick["char"], sel) if pick and sel else None,
    })


def _against_counts(conn: sqlite3.Connection, ctx: _Context, *, side: str | None) -> dict[str, dict]:
    """Batting counts against each pitcher, from the plays (event outcomes, so they can
    differ from the box by about a hit a game), per bucket so wOBA uses each game's own
    weights: {char: {bucket: counts}}."""
    games = {r["game_id"]: dict(r) for r in conn.execute("SELECT * FROM games")}
    out: dict[str, dict] = defaultdict(lambda: defaultdict(lambda: dict.fromkeys(BAT_KEYS, 0)))
    for e in conn.execute("SELECT game_id, batting_team, pitcher_char, pa_outcome FROM events "
                          "WHERE pa_end = 1 AND pa_outcome IS NOT NULL"):
        g = games.get(e["game_id"])
        if not g or not _on_side(side, _other(e["batting_team"]), g["my_side"]):
            continue
        c = out[e["pitcher_char"]][ctx.key(g)]
        o = e["pa_outcome"]
        c["PA"] += 1
        if o in HITS:
            c["H"] += 1
            c[o] += 1
        key = {"BB": "BB", "HBP": "HBP", "K": "K", "SF": "SF", "SH": "SH"}.get(o)
        if key:
            c[key] += 1
        if o not in ("BB", "HBP", "SF", "SH"):
            c["AB"] += 1
    return out


def _discipline(pitches: list[dict]) -> dict:
    """What batters did with a set of pitches: swings, misses, the zone and chases."""
    n = len(pitches)
    swings = [p for p in pitches if is_swing(p)]
    zoned = [p for p in pitches if p["in_zone"] is not None]
    outside = [p for p in zoned if not p["in_zone"]]
    chased = [p for p in outside if is_swing(p)]
    xs = [p["xba"] for p in pitches if p["pa_end"] and p.get("xba") is not None]
    def div(a, b):
        return a / b if b else None
    return {
        "pitches": n,
        "swing_pct": div(len(swings), n),
        "whiff_pct": div(sum(not p["contact"] for p in swings), len(swings)),
        "zone_pct": div(len(zoned) - len(outside), len(zoned)),
        "chase_pct": div(len(chased), len(outside)),
        "star_pct": div(sum(bool(p["star_pitch"]) for p in pitches), n),
        "xBA": div(sum(xs), len(xs)),
        "xba_ab": len(xs),
    }


def _pitching_row(char: str, rows: list[dict], against: dict, pitches: list[dict],
                  ctx: _Context, wpa: float) -> dict:
    """One pitcher's (or a staff's) line: the box (ERA, FIP, WHIP, rates), ERA- and FIP-
    against the league in your games, batting against from the plays, what batters did
    with the pitches, and WPA on the mound."""
    groups: dict = defaultdict(list)
    for r in rows:
        groups[ctx.key(r)].append(r)
    parts = [(ctx.league(k), _pit(g, ctx.league(k)), sum(r["outs_pitched"] for r in g)) for k, g in groups.items()]
    line = _pit(rows, None)
    line["FIP"] = _wmean((p["FIP"], n) for _, p, n in parts)
    lg_era = _wmean((lg["pit"].get("ERA"), n) for lg, _, n in parts)
    line["ERA_minus"] = 100 * line["ERA"] / lg_era if line["ERA"] is not None and lg_era else None
    line["FIP_minus"] = 100 * line["FIP"] / lg_era if line["FIP"] is not None and lg_era else None
    line["ERA_reg"] = shrink(line["ERA"], line["outs"], lg_era, SHRINK_OUTS)
    total = dict.fromkeys(BAT_KEYS, 0)
    wobas = []
    for key, c in against.items():
        for k in BAT_KEYS:
            total[k] += c[k]
        wobas.append((batting_line(c, ctx.league(key)["weights"])["wOBA"], c["PA"]))
    vs = batting_line(total)
    lg_woba = _wmean((lg["bat"].get("wOBA"), n) for lg, _, n in parts)
    return {
        "char": char,
        "games": len({r["game_id"] for r in rows}),
        "pitching": line,
        "lg": {"ERA": lg_era, "wOBA": lg_woba},
        "against": {"PA": vs["PA"], "AVG": vs["AVG"], "OBP": vs["OBP"], "SLG": vs["SLG"], "OPS": vs["OPS"],
                    "BABIP": vs["BABIP"], "wOBA": _wmean(wobas), "HR": vs["HR"], "XBH": vs["2B"] + vs["3B"] + vs["HR"]},
        "pitches": _discipline(pitches),
        "wpa": wpa,
    }


def pitching_stats(conn: sqlite3.Connection, bs: BaselineSet | None, *, side: str | None = "mine") -> dict:
    """Overall and advanced pitching for a side: the staff as one line (`team`) and each
    pitcher (`pitchers`, most outs first). Box stats are every game on that side; batting
    against comes from the plays and pitch rates from the pitches (local games only)."""
    ctx = _Context(conn, bs)
    rows = [r for r in _char_rows(conn, side=side) if r["outs_pitched"] or r["batters_faced"]]
    by_char: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_char[r["char"]].append(r)
    against = _against_counts(conn, ctx, side=side)
    pitch_rows = [p for p in _pitch_rows(conn, bs) if _on_side(side, p["team"], p["my_side"])]
    by_pitcher: dict[str, list[dict]] = defaultdict(list)
    for p in pitch_rows:
        by_pitcher[p["pitcher_char"]].append(p)
    wpa = _wpa_by_char(conn, ctx, side=side)
    pitchers = [_pitching_row(c, rs, against.get(c, {}), by_pitcher.get(c, []), ctx, wpa[c][1] if c in wpa else 0.0)
                for c, rs in by_char.items()]
    pitchers.sort(key=lambda p: (-p["pitching"]["outs"], p["char"]))
    staff: dict = defaultdict(lambda: dict.fromkeys(BAT_KEYS, 0))
    for c in against.values():
        for key, counts in c.items():
            for k in BAT_KEYS:
                staff[key][k] += counts[k]
    team = _pitching_row("All", rows, staff, pitch_rows, ctx, sum(p["wpa"] for p in pitchers))
    out = _round({"side": side, "label": PITCHING_SIDE_LABELS.get(side), "team": team, "pitchers": pitchers})
    out["notes"] = findings.pitching_notes(out, side)
    return out


#: Fielding tallies the Team page sums over every fielder (fielding.fielding_tally's keys).
FIELD_TOTAL_KEYS = ("runs", "range_runs", "arm_runs", "dp_runs", "hits_saved", "balls", "errors",
                    "misplays", "dps", "dp_chances", "kills", "arm_chances")
#: A game decided by this many runs or more is a blowout on the Team page.
BLOWOUT_MARGIN = 5
#: Pythagorean exponent for expected winning percentage (Baseball-Reference's 1.83).
PYTHAG_EXP = 1.83


def _team_results(conn: sqlite3.Connection, games: list[dict], side: str | None) -> dict:
    """How one side's games went, from the box and the play-by-play's running score:
    W-L-T in splits (home/away, one-run, blowouts, extra innings, scored first, came from
    behind, gave up a lead), shutouts, Pythagorean wins, and runs scored and allowed by
    inning, per half-inning batted (innings past the game's length fold into "Extras")."""
    me_of = {g["game_id"]: (g["my_side"] if side != "opp" else _other(g["my_side"])) for g in games}
    # Running score after each event, in order, per game.
    first: dict[int, str] = {}
    trailed: set[int] = set()
    led: set[int] = set()
    halves: dict[tuple[str, str], set] = defaultdict(set)   # (side, inning key) -> {(game, inning)}
    inning_runs: Counter = Counter()                         # (side, inning key)
    selected = {g["game_id"]: g["innings_selected"] or 9 for g in games}
    for e in conn.execute("SELECT game_id, inning, batting_team, away_score, home_score, runs_on_play FROM events "
                          "ORDER BY game_id, event_num"):
        gid = e["game_id"]
        me = me_of.get(gid)
        if me is None:
            continue
        key = str(e["inning"]) if e["inning"] <= selected[gid] else "Extras"
        who = "us" if e["batting_team"] == me else "them"
        halves[(who, key)].add((gid, e["inning"]))
        r = e["runs_on_play"] or 0
        inning_runs[(who, key)] += r
        us = e[f"{me}_score"] + (r if who == "us" else 0)
        them = e[f"{_other(me)}_score"] + (r if who == "them" else 0)
        if gid not in first and us != them:
            first[gid] = "us" if us > them else "them"
        if us < them:
            trailed.add(gid)
        if us > them:
            led.add(gid)

    def wlt(sel: list[dict]) -> dict:
        c = Counter()
        for g in sel:
            me = me_of[g["game_id"]]
            us, them = g[f"{me}_score"], g[f"{_other(me)}_score"]
            c["W" if us > them else "L" if us < them else "T"] += 1
        return {"G": len(sel), "W": c["W"], "L": c["L"], "T": c["T"]}

    def margin(g: dict) -> int:
        me = me_of[g["game_id"]]
        return abs(g[f"{me}_score"] - g[f"{_other(me)}_score"])

    splits = [
        ("home", "At home", [g for g in games if me_of[g["game_id"]] == "home"]),
        ("away", "On the road", [g for g in games if me_of[g["game_id"]] == "away"]),
        ("one_run", "One-run games", [g for g in games if margin(g) == 1]),
        ("blowout", f"Decided by {BLOWOUT_MARGIN}+", [g for g in games if margin(g) >= BLOWOUT_MARGIN]),
        ("extras", "Extra innings", [g for g in games if (g["innings_played"] or 0) > (g["innings_selected"] or 9)]),
        ("scored_first", "Scored first", [g for g in games if first.get(g["game_id"]) == "us"]),
        ("allowed_first", "Gave up the first run", [g for g in games if first.get(g["game_id"]) == "them"]),
        ("trailed", "Trailed at some point", [g for g in games if g["game_id"] in trailed]),
        ("led", "Led at some point", [g for g in games if g["game_id"] in led]),
    ]
    rs = sum(g[f"{me_of[g['game_id']]}_score"] for g in games)
    ra = sum(g[f"{_other(me_of[g['game_id']])}_score"] for g in games)
    pythag = rs ** PYTHAG_EXP / (rs ** PYTHAG_EXP + ra ** PYTHAG_EXP) if rs + ra else None
    keys = sorted({k for _, k in halves if k != "Extras"}, key=int) + (["Extras"] if any(k == "Extras" for _, k in halves) else [])
    by_inning = []
    for k in keys:
        hu, ht = len(halves[("us", k)]), len(halves[("them", k)])
        by_inning.append({"inning": k, "halves": hu, "RS": inning_runs[("us", k)], "RA": inning_runs[("them", k)],
                          "RS_per": inning_runs[("us", k)] / hu if hu else None,
                          "RA_per": inning_runs[("them", k)] / ht if ht else None})
    return {
        "splits": [{"key": k, "label": label, **wlt(sel)} for k, label, sel in splits],
        "shutouts": {"for": sum(g[f"{_other(me_of[g['game_id']])}_score"] == 0 for g in games),
                     "against": sum(g[f"{me_of[g['game_id']]}_score"] == 0 for g in games)},
        "pythag": {"pct": pythag, "W": pythag * len(games) if pythag is not None else None, "exp": PYTHAG_EXP},
        "blowout_margin": BLOWOUT_MARGIN,
        "by_inning": by_inning,
    }


def team_stats(conn: sqlite3.Connection, bs: BaselineSet | None, *, side: str | None = "mine") -> dict:
    """One side's totals across every game: record and runs, the lineup as one hitter (the
    same line a character gets: wOBA, wRC+, xBA, regressed rates), the staff's pitching
    (pitching_stats), fielding runs and WPA. Per-character breakouts come from
    `characters` and `pitching_stats`."""
    ctx = _Context(conn, bs)
    rows = _char_rows(conn, side=side)
    exp = _expected_by_char(conn, bs, side=side)
    x = (sum(v[0] for v in exp.values()), sum(v[1] for v in exp.values())) if exp else None
    wpa = _wpa_by_char(conn, ctx, side=side)
    w = [sum(v[i] for v in wpa.values()) for i in range(3)]
    bat = _char_summary("All", rows, ctx, x, w)
    games = [dict(g) for g in conn.execute("SELECT * FROM games WHERE my_side IS NOT NULL ORDER BY start_ts")]
    rec = Counter()
    rs = ra = 0
    for g in games:
        me = g["my_side"] if side != "opp" else _other(g["my_side"])
        us, them = g[f"{me}_score"], g[f"{_other(me)}_score"]
        rs, ra = rs + us, ra + them
        rec["W" if us > them else "L" if us < them else "T"] += 1
    innings = sum(g["innings_played"] or 0 for g in games)
    fld_rows = _fielding_rows(conn, ctx, bs, side=side)[0]
    fld = sum(r["runs"] for r in fld_rows)
    fld_totals = {k: sum(r[k] for r in fld_rows) for k in FIELD_TOTAL_KEYS}
    pitching = pitching_stats(conn, bs, side=side)
    return _round({
        "side": side,
        "record": {"G": len(games), "W": rec["W"], "L": rec["L"], "T": rec["T"], "RS": rs, "RA": ra,
                   "RS_per_game": rs / len(games) if games else None, "RA_per_game": ra / len(games) if games else None,
                   "innings": innings},
        "batting": bat["batting"], "regressed": bat["regressed"], "lg": bat["lg"], "park_factor": bat["park_factor"],
        "wpa": bat["wpa"], "fielding_runs": fld, "fielding": fld_totals,
        "results": _team_results(conn, games, side),
        "pitching": pitching,
        # The cards each stat page opens with (findings.py): batting's in full for the
        # Characters page, and Team picks the best bat, arm and glove from all three.
        "notes": {"batting": findings.batting_notes(characters(conn, bs, side=side), side),
                  "pitching": pitching["notes"],
                  "fielding": _round(findings.fielding_notes(fld_rows, side))},
    })
