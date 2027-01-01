"""Fielding credit: hits saved, range, arm and double-play runs, errors and misplays (pure).

Every ball a fielder played is set against what an average fielder does with a ball
like it (the landing model with no fielding offset, `odds.ball_cell(b, c, 0.0)`), and
the first fielder gets the difference. Arm chances (a runner on base when an outfielder
plays a single, double or caught fly) and double-play chances (a grounder to an
infielder with a runner on first and under two outs) are set against the pool's `arm`
and `dp` tables, valued with its RE24. Rio logs only the first fielder, so a relay or a
pivot is credited to him.
"""

from __future__ import annotations

import math

from .baselines import Baselines, xba_key
from .batted import BUNT_SWINGS, NO_BOBBLE, _caught, _flight_of
from .odds import BALLS_IN_PLAY, LANDING_MIN_N, LANDING_PRIOR_N, ball_cell, hit_mix
from .fences import GROUND_Y
from .stats import Weights

POSITIONS = ("P", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
OUTFIELD = ("LF", "CF", "RF")
INFIELD = ("P", "1B", "2B", "SS", "3B")
ERROR_KINDS = {"Error - Input": "input", "Error - Chem": "chem", "Error": "input"}
STUNS = {"Fireball", "Garlic knockout"}  # the batter's special ball stunned the fielder
OUT_END = 0  # runner end codes: 1, 2, 3 = on that base; 4 = scored; 0 = out (Rio's 255)
SCORED = 4
RIO_OUT = 255

FIELD_SHRINK_BATTERS = 300  # range and DP runs per batter: batters of prior
FIELD_SHRINK_ARM = 100  # arm runs per chance: chances of prior
FIELD_SHRINK_BALLS = 200  # errors per ball: balls of prior
FIELD_MIN_BATTERS = 100  # a community cell under this is faint on the grid
FIELDING_NOTE_RUNS = 1.0  # a side's fielding runs in a game worth a story note
ARM_DIST_BIN = 10.0  # metres

HIT_VALUE = {"1B": "single", "2B": "double", "3B": "triple"}
ACTUAL = {"1B": "1B", "2B": "2B", "3B": "3B", "HR": "3B", "ROE": "1B"}  # inside-the-park HR = triple
TALLY_KEYS = ("batters", "balls", "hits_saved", "range_runs", "arm_runs", "arm_chances", "kills",
              "dp_runs", "dp_chances", "dps", "errors", "input", "chem", "misplays", "stuns")


def in_park(cell: dict) -> dict[str, float]:
    """A ball's chance of each in-park result (1B, 2B, 3B, OUT): the homer share dropped
    and the rest renormalized, since nobody fields a ball over the wall."""
    mix = hit_mix(cell)
    stay = 1 - mix["HR"]
    if stay <= 1e-9:
        return {"1B": 0.0, "2B": 0.0, "3B": 0.0, "OUT": 1.0}
    out = {o: mix[o] / stay for o in HIT_VALUE}
    out["OUT"] = max(0.0, 1 - sum(out.values()))
    return out


def ball_credit(cell: dict, outcome: str, w: Weights) -> tuple[float, float]:
    """(hits saved, range runs) on one ball: expected minus actual, so positive is good
    fielding. An ROE counts as a single and an inside-the-park homer as a triple."""
    p = in_park(cell)
    expect_runs = sum(p[o] * getattr(w, k) for o, k in HIT_VALUE.items())
    actual = ACTUAL.get(outcome)
    hit = 1.0 if actual else 0.0
    actual_runs = getattr(w, HIT_VALUE[actual]) if actual else 0.0
    return (1 - p["OUT"]) - hit, expect_runs - actual_runs


def re(re24: dict, outs: int, bases: int) -> float:
    """Runs to come from a base-out state; 0 once the half is over."""
    if outs >= 3:
        return 0.0
    return re24.get(f"{outs}:{bases}", 0.0)


def arm_play(event: dict, contact: dict, batter_out_type: str | None) -> str | None:
    """The kind of arm chance a ball to the outfield gives runners: "1B", "2B", or "fly"
    (caught, with under two outs before it); None otherwise."""
    if (contact or {}).get("fielder_pos") not in OUTFIELD:
        return None
    outcome = event.get("pa_outcome")
    if outcome in ("1B", "2B"):
        return outcome
    if outcome in ("OUT", "SF") and (event.get("outs") or 0) < 2:
        # An outfielder's out is a catch unless something says it was a force or tag.
        if _caught(outcome, event.get("result_of_ab"), batter_out_type) is not False:
            return "fly"
    return None


def arm_keys(start: int, play: str, pos: str, outs: int, dist: float | None) -> tuple[str, str | None]:
    coarse = f"{start}:{play}:{pos}:{outs}"
    return coarse, (f"{coarse}:{int(dist // ARM_DIST_BIN)}" if dist is not None else None)


def _levels(table: dict, keys) -> list[list[int]]:
    return [t for k in keys or () if k and (t := table.get(k)) and t[0] >= LANDING_MIN_N]


def end_probs(table: dict[str, list[int]], keys) -> dict[int, float] | None:
    """Where a runner ends up from this spot: {1, 2, 3, 4 (scored), 0 (out): chance}.
    Rows are [n, end1, end2, end3, scored, out]; the fine level is blended toward the
    coarse one as the landing table is."""
    out = None
    for t in _levels(table or {}, keys):
        n = t[0]
        p = {1: t[1] / n, 2: t[2] / n, 3: t[3] / n, SCORED: t[4] / n, OUT_END: t[5] / n}
        if out:
            w = n / (n + LANDING_PRIOR_N)
            p = {k: w * v + (1 - w) * out[k] for k, v in p.items()}
        out = p
    return out


def _bit(base: int) -> int:
    return 1 << (base - 1)


def _place(bases: int, runs: int, base: int, forward: bool) -> tuple[int, int]:
    """Put a runner on `base`, moving whoever is there on (forward: a base further, home
    scoring) or back; nobody fits behind first, so a runner pushed back from there is lost."""
    if bases & _bit(base):
        nxt = base + 1 if forward else base - 1
        if nxt == SCORED:
            runs += 1
        elif nxt >= 1:
            bases, runs = _place(bases, runs, nxt, forward)
    return bases | _bit(base), runs


def swap_value(re24: dict, outs: int, bases: int, runs: int, actual: int, alt: int) -> float:
    """Runs on the play plus runs to come, had this runner ended at `alt` instead of
    `actual` (outs, bases and runs are the state after the play as it happened). Another
    runner on `alt` moves out of the way: back if this one would have been held, on if
    he'd have gone further."""
    if actual == OUT_END:
        outs -= 1
    elif actual == SCORED:
        runs -= 1
    else:
        bases &= ~_bit(actual)
    if alt == OUT_END:
        outs += 1
    elif alt == SCORED:
        runs += 1
    else:
        bases, runs = _place(bases, runs, alt, forward=actual in (1, 2, 3) and alt > actual)
    return runs + re(re24, outs, bases)


def dp_keys(pos: str, outs: int, bases: int, xkey: str | None) -> tuple[str, str | None]:
    coarse = f"{pos}:{outs}:{bases}"
    return coarse, (f"{coarse}:{xkey}" if xkey else None)


def dp_rate(table: dict[str, list[int]], keys) -> float | None:
    """How often an average fielder turns two on a chance like this. Rows are [n, turned]."""
    out = None
    for n, turned in _levels(table or {}, keys):
        p = turned / n
        out = p if out is None else (n / (n + LANDING_PRIOR_N)) * p + (LANDING_PRIOR_N / (n + LANDING_PRIOR_N)) * out
    return out


def dp_credit(re24: dict, p: float, turned: bool, outs: int, bases: int) -> float:
    """Runs a double-play chance was worth to the fielding side: turned or not against
    the average rate, times the gap between one out and two (the runner on first gone)."""
    gap = re(re24, outs + 1, bases) - re(re24, outs + 2, bases & ~1)
    return ((1.0 if turned else 0.0) - p) * gap


def error_kind(result_of_ab: str | None) -> str | None:
    return ERROR_KINDS.get(result_of_ab)


def misplay(contact: dict | None) -> str | None:
    bobble = (contact or {}).get("fielder_bobble")
    return None if bobble in NO_BOBBLE else bobble


def _end(result_base) -> int | None:
    if result_base == RIO_OUT:
        return OUT_END
    return result_base if result_base in (1, 2, 3, SCORED) else None


def _row(e: dict, team: str, c: dict, kind: str, runs: float, **extra) -> dict:
    return {"event_num": e["event_num"], "team": team, "char": c["fielder_char"], "pos": c["fielder_pos"],
            "kind": kind, "runs": runs, "hits_saved": None, "kill": None, "turned": None, "error": None,
            "misplay": None, **extra}


def _after(events: list[dict], i: int, runners: list[dict]) -> tuple[int, int]:
    """Outs and bases after event i: the next event's, in the same half; else 3 outs and
    whoever the runner rows (and a hit) left on base."""
    e = events[i]
    nxt = events[i + 1] if i + 1 < len(events) else None
    if nxt and (nxt["inning"], nxt["half"]) == (e["inning"], e["half"]):
        return nxt["outs"], nxt["base_state_before"] or 0
    bases = 0
    for r in runners:
        end = _end(r.get("result_base"))
        if end in (1, 2, 3):
            bases |= _bit(end)
    if not any(r.get("slot") == "batter" for r in runners) and e.get("pa_outcome") in HIT_VALUE:
        bases |= _bit(int(e["pa_outcome"][0]))  # community files have no batter row
    return 3, bases


def _balls(events: list[dict], contacts_by_ev: dict[int, dict]):
    """(index, event, contact, fielding team) for each ball a fielder played: a PA-ending
    ball in play, not a bunt, with a first fielder. A homer counts only inside the park
    (logged on the ground, as fences.py reads it)."""
    for i, e in enumerate(events):
        c = contacts_by_ev.get(e["event_num"])
        if not e.get("pa_end") or e.get("pa_outcome") not in BALLS_IN_PLAY or not c or not c.get("fielder_char") \
                or not c.get("fielder_pos") or (c.get("swing_type") or e.get("swing")) in BUNT_SWINGS:
            continue
        if e["pa_outcome"] == "HR" and (c.get("landing_y") is None or c["landing_y"] >= GROUND_Y):
            continue  # over the wall: nobody could field it, even when Rio names a fielder
        yield i, e, c, "home" if e["batting_team"] == "away" else "away"


def _arm_chances(e: dict, c: dict, runners: list[dict]) -> list[tuple[tuple[str, str | None], int]]:
    """Each runner's (arm keys, end) on an arm chance; empty when the play isn't one."""
    batter = next((r for r in runners if r.get("slot") == "batter"), None)
    play = arm_play(e, c, (batter or {}).get("out_type"))
    if not play:
        return []
    x, z = c.get("landing_x"), c.get("landing_z")
    dist = math.hypot(x, z) if x is not None and z is not None else None
    out = []
    for r in runners:
        start, end = r.get("initial_base"), _end(r.get("result_base"))
        if r.get("slot") != "batter" and start in (1, 2, 3) and end is not None:
            out.append((arm_keys(start, play, c["fielder_pos"], e.get("outs") or 0, dist), end))
    return out


def _dp_chance(b: Baselines, e: dict, c: dict) -> tuple[tuple[str, str | None], bool] | None:
    """A double-play chance's (keys, turned): a grounder to an infielder with a runner on
    first, under two outs, and at least one out made (a grounder through is range's)."""
    outs, bases, made = e.get("outs") or 0, e.get("base_state_before") or 0, e.get("outs_on_play") or 0
    if not (bases & 1 and outs < 2 and c["fielder_pos"] in INFIELD and made >= 1
            and _flight_of(c)[0] == "ground ball"):
        return None
    xkey = xba_key(b, c.get("contact_type"), c["ball_power"], c["vert_angle"]) \
        if b.xba_meta and c.get("ball_power") is not None and c.get("vert_angle") is not None else None
    return dp_keys(c["fielder_pos"], outs, bases, xkey), made >= 2


ARM_COL = {1: 1, 2: 2, 3: 3, SCORED: 4, OUT_END: 5}


def count_tables(games: list[tuple[list[dict], dict, dict]], b: Baselines) -> tuple[dict, dict]:
    """The pool's arm table ([n, end1, end2, end3, scored, out]) and double-play table
    ([n, turned]), at both key levels, from (events, contacts by event, runners by event)."""
    arm: dict[str, list[int]] = {}
    dp: dict[str, list[int]] = {}
    for events, contacts, runners in games:
        for _, e, c, _ in _balls(events, contacts):
            for keys, end in _arm_chances(e, c, runners.get(e["event_num"]) or []):
                for k in keys:
                    if k:
                        row = arm.setdefault(k, [0] * 6)
                        row[0] += 1
                        row[ARM_COL[end]] += 1
            if chance := _dp_chance(b, e, c):
                keys, turned = chance
                for k in keys:
                    if k:
                        row = dp.setdefault(k, [0, 0])
                        row[0] += 1
                        row[1] += turned
    return arm, dp


CENTERED = (("hits_saved", "balls"), ("range_runs", "balls"), ("arm_runs", "arm_chances"), ("dp_runs", "dp_chances"))


def centers(by_pos: dict[str, dict]) -> dict[str, dict[str, float]]:
    """Each position's average credit per ball (hits saved, range runs), per arm chance
    and per DP chance. The landing model doesn't know who played the ball, and a blooper
    an infielder catches is the same ball an outfielder plays as a hit, so fielders are
    measured against the average at their own position."""
    return {pos: {k: (t[k] / t[n] if t[n] else 0.0) for k, n in CENTERED} for pos, t in by_pos.items()
            if t["balls"] or t["arm_chances"] or t["dp_chances"]}


def pool_totals(games: list[tuple[list[dict], dict, dict]], batters: dict[tuple[str, str], int],
                b: Baselines) -> tuple[dict[str, dict[str, dict]], dict[str, dict[str, float]]]:
    """Community totals by character and position (char -> pos -> tally) and the position
    centers, credited against `b` with its arm and dp tables in place. The totals are
    centered, so the community's average fielder at each position is 0."""
    saved, b.field_center = b.field_center, {}
    try:
        rows = [r for events, contacts, runners in games for r in credits(events, contacts, runners, b)]
    finally:
        b.field_center = saved
    by_key = tally(rows, batters)
    by_pos: dict[str, dict] = {}
    for (_, pos), t in by_key.items():
        p = by_pos.setdefault(pos, empty_tally())
        for k, v in t.items():
            p[k] += v
    mid = centers(by_pos)
    out: dict[str, dict[str, dict]] = {}
    for (char, pos), t in sorted(by_key.items()):
        for k, n in CENTERED:
            t[k] -= t[n] * mid.get(pos, {}).get(k, 0.0)
        out.setdefault(char, {})[pos] = t
    return out, mid


def credits(events: list[dict], contacts_by_ev: dict[int, dict], runners_by_ev: dict[int, list[dict]],
            b: Baselines | None) -> list[dict]:
    """One game's credit rows, in event order: a range row per ball played, an arm row
    per runner on an arm chance and a dp row per double-play chance."""
    rows: list[dict] = []
    centers = (b.field_center if b else None) or {}
    for i, e, c, team in _balls(events, contacts_by_ev):
        outcome = e["pa_outcome"]
        mid = centers.get(c["fielder_pos"]) or {}
        cell = ball_cell(b, c, 0.0)[0] if b else None
        hs, runs = ball_credit(cell, outcome, b.weights) if cell else (None, 0.0)
        if cell:
            hs, runs = hs - mid.get("hits_saved", 0.0), runs - mid.get("range_runs", 0.0)
        rows.append(_row(e, team, c, "range", runs, hits_saved=hs, error=error_kind(e.get("result_of_ab")),
                         misplay=misplay(c)))
        if not b or not b.re24:
            continue
        runners = runners_by_ev.get(e["event_num"]) or []
        after_outs, after_bases = _after(events, i, runners)
        scored = e.get("runs_on_play") or 0
        if b.arm:
            for keys, end in _arm_chances(e, c, runners):
                probs = end_probs(b.arm, keys)
                if not probs:
                    continue
                exp = sum(p * swap_value(b.re24, after_outs, after_bases, scored, end, alt) for alt, p in probs.items())
                got = swap_value(b.re24, after_outs, after_bases, scored, end, end)
                rows.append(_row(e, team, c, "arm", exp - got - mid.get("arm_runs", 0.0), kill=end == OUT_END))
        if b.dp and (chance := _dp_chance(b, e, c)):
            keys, turned = chance
            p = dp_rate(b.dp, keys)
            if p is not None:
                runs = dp_credit(b.re24, p, turned, e.get("outs") or 0, e.get("base_state_before") or 0) \
                    - mid.get("dp_runs", 0.0)
                rows.append(_row(e, team, c, "dp", runs, turned=turned))
    return rows


def empty_tally() -> dict:
    return {k: 0 for k in TALLY_KEYS}


def tally(rows: list[dict], batters: dict[tuple[str, str], int]) -> dict[tuple[str, str], dict]:
    """Totals by (character, position); every (char, pos) with batters is there, played or not."""
    out: dict[tuple[str, str], dict] = {}
    for key, n in batters.items():
        out.setdefault(key, empty_tally())["batters"] += n
    for r in rows:
        t = out.setdefault((r["char"], r["pos"]), empty_tally())
        if r["kind"] == "range":
            t["balls"] += 1
            t["hits_saved"] += r["hits_saved"] or 0.0
            t["range_runs"] += r["runs"]
            if r["error"]:
                t["errors"] += 1
                t[r["error"]] += 1
            if r["misplay"]:
                t["stuns" if r["misplay"] in STUNS else "misplays"] += 1
        elif r["kind"] == "arm":
            t["arm_chances"] += 1
            t["arm_runs"] += r["runs"]
            t["kills"] += bool(r["kill"])
        else:
            t["dp_chances"] += 1
            t["dp_runs"] += r["runs"]
            t["dps"] += bool(r["turned"])
    return out


def _per(num: float, den: float, scale: float = 100.0) -> float | None:
    return scale * num / den if den else None


def rate(t: dict, prior: dict | None) -> dict:
    """A tally with its rates: fielding runs (range + arm + DP) per 100 batters at the
    position, each part per its own unit, errors per 100 balls; and `regressed`, each
    part pulled toward `prior`'s rate (0 without one; errors only with a prior)."""
    p = prior or {}
    bat, arm_n, balls = t["batters"], t["arm_chances"], t["balls"]
    runs = t["range_runs"] + t["arm_runs"] + t["dp_runs"]
    out = {**t, "runs": runs, "per100": _per(runs, bat), "range_per100": _per(t["range_runs"], bat),
           "arm_per_chance": _per(t["arm_runs"], arm_n, 1.0), "dp_per100": _per(t["dp_runs"], bat),
           "errors_per100": _per(t["errors"], balls)}
    k, ka, kb = FIELD_SHRINK_BATTERS, FIELD_SHRINK_ARM, FIELD_SHRINK_BALLS
    sr = (t["range_runs"] + k * (p.get("range_per100") or 0.0) / 100) / (bat + k)
    sd = (t["dp_runs"] + k * (p.get("dp_per100") or 0.0) / 100) / (bat + k)
    sa = (t["arm_runs"] + ka * (p.get("arm_per_chance") or 0.0)) / (arm_n + ka)
    pe = p.get("errors_per100")
    errors = out["errors_per100"] if pe is None else 100 * (t["errors"] + kb * pe / 100) / (balls + kb)
    out["regressed"] = {"per100": 100 * (sr * bat + sa * arm_n + sd * bat) / bat if bat else None,
                        "range_per100": 100 * sr, "arm_per_chance": sa, "dp_per100": 100 * sd,
                        "errors_per100": errors}
    return out
