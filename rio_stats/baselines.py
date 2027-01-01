"""League baselines computed from a pool of games (community + local).

RE24 (run expectancy by outs/base state), linear weights and wOBA weights,
the FIP constant, a win-expectancy table and expected-hit rates by contact
(hit, total-base, single, double, triple and home-run rates per contact type, power
and launch angle).
"""

import json
import math
import os
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from sqlite3 import Connection

from . import fences as fence_map
from .stats import FIP_WEIGHTS, Weights, batting_line, box_batting_counts, box_pitching_counts, fip_raw, pitching_line

POOL_MIN_GAMES = 300  # community games a rule set needs before it gets its own baselines
NO_MODE = -1  # Rio writes TagSetID -1 when no game mode is selected
BASE_GAME_TAG_SET = 79  # "Mario Baseball (Base Game + QoL)": QoL-only codes, same rules as no mode
ALL_POOL = "all"
WE_DIFF_CLAMP = 6
# Fallback runs-per-half-inning distribution (0..6+) before any community sync (~1.2 R/inning).
DEFAULT_RUN_DIST = [0.45, 0.22, 0.13, 0.08, 0.05, 0.03, 0.04]
WP_DIFF_LIMIT = 15  # margins beyond this are treated as decided
# Your games' scoring rate is blended with the pool's as if the pool had this many
# half-innings: the pool sets the shape of how innings go, your games set the level.
SCORING_PRIOR_HALVES = 50
HITS = {"1B": 1, "2B": 2, "3B": 3, "HR": 4}
# Per-ball rate of each hit type in an xBA cell. Files written before these existed have
# only h_rate and tb_rate (hr_rate came next); odds.py works with whatever a cell has.
HIT_RATES = {"1B": "single_rate", "2B": "double_rate", "3B": "triple_rate", "HR": "hr_rate"}
OUT_OUTCOMES = ("OUT", "K")
WEIGHT_FIELDS = {"BB": "bb", "HBP": "hbp", "1B": "single", "2B": "double", "3B": "triple", "HR": "hr"}
RUN_CAP = 6  # run distributions lump 6+ runs together
PARK_MIN_GAMES = 30
# A rule set's run expectancy in each state is blended with this many PAs of the
# all-games pool's, rescaled to the rule set's level, so a thin state can't put a
# runner on base below the empty bases (`rio audit re24`).
RE24_PRIOR_PA = 100
PARK_SHRINK_GAMES = 50
POWER_BIN = 20
# Landing-spot bins (odds.landing_cell): spray in degrees off the center-field line,
# distance in metres, hang time in frames (grounders ~10-40, liners ~60-100, flies 150+).
LANDING_META = {"spray_bin": 10.0, "spray_limit": 45.0, "dist_bin": 5.0, "hang_edges": [30, 60, 100, 160, 200]}
BALLS_IN_PLAY = ("1B", "2B", "3B", "HR", "OUT", "SF", "FC", "ROE")
BUNT_SWINGS = ("None", "Bunt")  # contact with no swing is a bunt (batted.BUNT_SWINGS)
ANGLE_BINS = 8
ANGLE_CLIP = 0.01  # bin launch angles between the 1st and 99th percentile; outliers join the end bins
ANGLE_UNITS = 4096  # Rio angles: 4096 per full turn, negative launch angles wrap to just under 4096
# Launch-angle binning (degrees) before any community sync.
DEFAULT_XBA_META = {"angle_min": -15.0, "angle_max": 60.0, "angle_unit": "deg", "power_bin": POWER_BIN,
                    "angle_bins": ANGLE_BINS}


@dataclass
class Baselines:
    pool: dict
    re24: dict[str, float] = field(default_factory=dict)
    re24_n: dict[str, int] = field(default_factory=dict)  # PAs behind each re24 state
    linear_weights: dict[str, float] = field(default_factory=dict)
    weights: Weights = field(default_factory=Weights.default)
    league: dict = field(default_factory=dict)
    fip_const: float | None = None
    xba: dict[str, dict] = field(default_factory=dict)
    xba_meta: dict = field(default_factory=dict)
    # Balls by where they came down (odds.landing_cell): "spray:dist[:hang]" -> [n, 1B, 2B, 3B, HR]
    landing: dict[str, list[int]] = field(default_factory=dict)
    landing_meta: dict = field(default_factory=dict)
    # Each park's fence by spray slice (fences.estimate); built in the all-games pool only
    fences: dict[str, list[dict]] = field(default_factory=dict)
    park_factors: dict[str, float] = field(default_factory=dict)
    run_dist: dict[str, list[float]] = field(default_factory=dict)  # "outs:bases" -> P(0..RUN_CAP+ more runs)
    # Fielding (fielding.py): where runners end up on arm chances, "start:play:pos:outs[:dist]" ->
    # [n, end1, end2, end3, scored, out]; double plays turned, "pos:outs:bases[:xba key]" -> [n, turned];
    # and community totals by character and position (char -> pos -> tally)
    arm: dict[str, list[int]] = field(default_factory=dict)
    dp: dict[str, list[int]] = field(default_factory=dict)
    fielding: dict[str, dict[str, dict]] = field(default_factory=dict)
    # Each position's average credit (fielding.centers), taken off every play so fielders
    # are measured against the community's average at their own position
    field_center: dict[str, dict[str, float]] = field(default_factory=dict)


@dataclass
class BaselineSet:
    """One Baselines per rule set present in your games, plus an all-games pool.

    `tag_sets` maps a (normalized) tag set to its pool key; sets with too few
    community games map to ALL_POOL. `default` is the pool for your most common set,
    used where a single context is needed (labels, per-character league lines).
    """

    pools: dict[str, Baselines]
    tag_sets: dict[str, str] = field(default_factory=dict)
    default: str = ALL_POOL

    @property
    def main(self) -> Baselines:
        return self.pools[self.default]

    def key_for(self, tag_set_id) -> str:
        key = self.tag_sets.get(str(normalize_tag_set(tag_set_id)))
        if key in self.pools:
            return key
        return ALL_POOL if ALL_POOL in self.pools else self.default

    def for_tag_set(self, tag_set_id) -> Baselines:
        return self.pools[self.key_for(tag_set_id)]

    @property
    def fences(self) -> dict[str, list[dict]]:
        """The parks' fences: geometry, not rules, so from every game (the all pool)."""
        return (self.pools.get(ALL_POOL) or self.main).fences


def normalize_tag_set(tag_set_id):
    """No-mode games play by the base-game rules (tag set 79 only adds QoL codes)."""
    return BASE_GAME_TAG_SET if tag_set_id == NO_MODE else tag_set_id


def innings_remaining(innings_selected: int | None, inning: int) -> int:
    """Full innings left after this one; extra innings collapse to -1. Keying on this
    lets a 5-inning game's 1st inning borrow from 9-inning games' 5th inning."""
    return max(-1, (innings_selected or 9) - inning)


def _clamp(diff: int) -> int:
    return max(-WE_DIFF_CLAMP, min(WE_DIFF_CLAMP, diff))


def _games(conns: list[Connection]) -> list[tuple[Connection, dict]]:
    return [(c, dict(r)) for c in conns for r in c.execute("SELECT * FROM games")]


def _tagged(games, tag_set) -> list:
    return [(c, g) for c, g in games if tag_set is not None and normalize_tag_set(g["tag_set_id"]) == tag_set]


def _community_count(games) -> int:
    return sum(g.get("source") == "community" for _, g in games)


def _pool(conns: list[Connection], tag_set: int | None, pool_name: str | None = None):
    games = _games(conns)
    tagged = _tagged(games, tag_set)
    if _community_count(tagged) >= POOL_MIN_GAMES:
        return tagged, {"label": pool_name or f"tag set {tag_set}", "games": len(tagged), "tag_set": tag_set}
    return games, {"label": "all games", "games": len(games), "tag_set": None}


def _halves(events: list[dict], game: dict):
    """Yield (events_in_half, end_score_of_batting_team) for complete half-innings."""
    by_half: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for e in events:
        by_half[(e["inning"], e["half"])].append(e)
    keys = sorted(by_half)
    for i, k in enumerate(keys):
        evs = by_half[k]
        last = evs[-1]
        bat = last["batting_team"]
        end_score = last[f"{bat}_score"] + (last["runs_on_play"] or 0)
        three_outs = last["outs"] + (last["outs_on_play"] or 0) >= 3
        walk_off = k[1] == 1 and game["quitter"] is None and game["home_score"] > game["away_score"]
        if i < len(keys) - 1 or three_outs or walk_off:
            yield evs, end_score


def backoff_re24(re24: dict[str, float], n: dict[str, int], prior: dict[str, float]) -> dict[str, float]:
    """Each state's run expectancy blended with RE24_PRIOR_PA of `prior`'s, rescaled by
    the two tables' ratio at 0 outs, bases empty (the best-sampled state), so the prior
    lends its ordering without its level (ranked modes score ~35% more)."""
    level = re24["0:0"] / prior["0:0"] if re24.get("0:0") and prior.get("0:0") else 1.0
    return {k: (n.get(k, 0) * v + RE24_PRIOR_PA * level * prior[k]) / (n.get(k, 0) + RE24_PRIOR_PA)
            if k in prior else v for k, v in re24.items()}


def compute_baselines(conns: list[Connection], *, tag_set: int | None, min_n: int = 10,
                      pool_name: str | None = None, prior: Baselines | None = None) -> Baselines:
    """One pool's baselines. With `prior` (the all-games pool), its RE24, and so its
    linear weights, back off toward the prior's in thin states (backoff_re24)."""
    pool_games, pool = _pool(conns, tag_set, pool_name)
    b = Baselines(pool=pool)

    re_samples: dict[str, list[float]] = defaultdict(list)
    complete: list[list[dict]] = []
    box_rows, contact_rows = [], []
    field_games, community_games = [], []
    batters: dict[tuple[str, str], int] = defaultdict(int)

    for conn, g in pool_games:
        gid = g["game_id"]
        events = [dict(r) for r in conn.execute(
            "SELECT * FROM events WHERE game_id = ? ORDER BY event_num", (gid,))]
        for evs, end_score in _halves(events, g):
            complete.append(evs)
            for e in evs:
                if e["pa_end"]:
                    bat = e["batting_team"]
                    re_samples[f"{e['outs']}:{e['base_state_before']}"].append(end_score - e[f"{bat}_score"])

        box_rows += [dict(r) for r in conn.execute("SELECT * FROM char_games WHERE game_id = ?", (gid,))]
        # Bunts (contact with no swing) stay out of the xBA cells, the landing table and the
        # fences: a bunt single would count as a hit off a swing.
        contact_rows += [dict(r) for r in conn.execute(
            "SELECT c.contact_type, c.ball_power, c.vert_angle, c.landing_x, c.landing_y, c.landing_z, c.hang_time, "
            "c.swing_type, e.swing, e.pa_outcome, ? AS stadium FROM contacts c "
            "JOIN events e USING (game_id, event_num) WHERE c.game_id = ? AND e.pa_end = 1 "
            "AND COALESCE(c.swing_type, e.swing, '') NOT IN ('None', 'Bunt')", (g.get("stadium"), gid))]
        contacts = {r["event_num"]: dict(r) for r in conn.execute(
            "SELECT * FROM contacts WHERE game_id = ? AND fielder_char IS NOT NULL", (gid,))}
        runners: dict[int, list[dict]] = defaultdict(list)
        for r in conn.execute("SELECT * FROM runners WHERE game_id = ?", (gid,)):
            runners[r["event_num"]].append(dict(r))
        field_games.append((events, contacts, runners))
        if g.get("source") == "community":
            community_games.append(field_games[-1])
            for r in conn.execute("SELECT char, position, SUM(batters) AS n FROM char_positions "
                                  "WHERE game_id = ? GROUP BY char, position", (gid,)):
                batters[r["char"], r["position"]] += r["n"]

    b.re24 = {k: sum(v) / len(v) for k, v in re_samples.items()}
    b.re24_n = {k: len(v) for k, v in re_samples.items()}
    if prior and prior.re24:
        b.re24 = backoff_re24(b.re24, b.re24_n, prior.re24)
    b.run_dist = {
        k: [sum(min(RUN_CAP, r) == i for r in v) / len(v) for i in range(RUN_CAP + 1)]
        for k, v in re_samples.items()
    }
    b.park_factors = _park_factors([g for _, g in pool_games])
    pool_pa = sum(len([e for e in evs if e["pa_end"]]) for evs in complete)
    pool_runs = sum(e["runs_on_play"] or 0 for evs in complete for e in evs)

    # Linear weights: RE_after - RE_before + runs, averaged per outcome.
    lw_samples: dict[str, list[float]] = defaultdict(list)
    for evs in complete:
        for i, e in enumerate(evs):
            if not e["pa_end"]:
                continue
            before = b.re24.get(f"{e['outs']}:{e['base_state_before']}", 0.0)
            nxt = evs[i + 1] if i + 1 < len(evs) else None
            after = b.re24.get(f"{nxt['outs']}:{nxt['base_state_before']}", 0.0) if nxt else 0.0
            lw_samples[e["pa_outcome"]].append(after - before + (e["runs_on_play"] or 0))
    b.linear_weights = {k: sum(v) / len(v) for k, v in lw_samples.items()}

    out_vals = [x for o in OUT_OUTCOMES for x in lw_samples.get(o, [])]
    out_value = sum(out_vals) / len(out_vals) if out_vals else 0.0
    default = Weights.default()
    w = {}
    for outcome, attr in WEIGHT_FIELDS.items():
        samples = lw_samples.get(outcome, [])
        w[attr] = (sum(samples) / len(samples) - out_value) if len(samples) >= min_n and out_vals else getattr(default, attr)
    computed = any(len(lw_samples.get(o, [])) >= min_n for o in WEIGHT_FIELDS)
    weights = Weights(**w, scale=1.0, source=f"pool: {pool['label']}" if computed else "default")

    bat = box_batting_counts(box_rows)
    raw_line = batting_line(bat, weights)
    if raw_line["wOBA"] and raw_line["OBP"]:
        weights.scale = raw_line["OBP"] / raw_line["wOBA"]
    b.weights = weights

    pit = box_pitching_counts(box_rows)
    league_bat = batting_line(bat, weights)
    fip_w = _fip_weights(b.linear_weights, bat)
    b.fip_const = fip_constant(pit, fip_w)
    league_pit = pitching_line(pit, b.fip_const, fip_weights=fip_w)

    by_char: dict[str, list[dict]] = defaultdict(list)
    for r in box_rows:
        by_char[r["char"]].append(r)
    b.league = {
        "R_per_PA": pool_runs / pool_pa if pool_pa else None,
        "batting": league_bat,
        "pitching": league_pit,
        "chars": {
            c: {
                "batting": batting_line(box_batting_counts(rows), weights),
                "pitching": pitching_line(box_pitching_counts([r for r in rows if r["outs_pitched"]]), b.fip_const,
                                          fip_weights=fip_w),
            }
            for c, rows in sorted(by_char.items())
        },
    }

    angles = sorted(launch_deg(r["vert_angle"]) for r in contact_rows if r["vert_angle"] is not None)
    if angles:
        cut = int(len(angles) * ANGLE_CLIP)
        lo, hi = angles[cut], angles[len(angles) - 1 - cut]
        b.xba_meta = {"angle_min": lo, "angle_max": hi, "angle_unit": "deg", "power_bin": POWER_BIN,
                      "angle_bins": ANGLE_BINS}
        cells: dict[str, Counter] = defaultdict(Counter)
        for r in contact_rows:
            if r["ball_power"] is None or r["vert_angle"] is None:
                continue
            cells[xba_key(b, r["contact_type"], r["ball_power"], r["vert_angle"])].update(["n", r["pa_outcome"]])
        b.xba = {k: _xba_cell(c) for k, c in cells.items()}
    b.landing = landing_table(contact_rows, LANDING_META)
    b.landing_meta = dict(LANDING_META) if b.landing else {}
    if tag_set is None:
        b.fences = fence_map.estimate([r for r in contact_rows if r["pa_outcome"] in BALLS_IN_PLAY])
    from . import fielding  # fielding -> odds -> baselines: a module-level import would be circular
    b.arm, b.dp = fielding.count_tables(field_games, b)
    b.fielding, b.field_center = fielding.pool_totals(community_games, dict(batters), b)
    return b


def landing_keys(meta: dict, x: float | None, z: float | None, hang: float | None) -> tuple[str, str | None] | None:
    """A ball's (spray:distance, spray:distance:hang) bins; None without a landing spot.
    Spray beyond the limit (foul-line hugging) joins the end bins."""
    if x is None or z is None:
        return None
    lim, width = meta["spray_limit"], meta["spray_bin"]
    spray = max(-lim, min(lim - 1e-9, math.degrees(math.atan2(x, z))))
    sd = f"{math.floor(spray / width)}:{math.floor(math.hypot(x, z) / meta['dist_bin'])}"
    if hang is None:
        return sd, None
    return sd, f"{sd}:{sum(hang >= e for e in meta['hang_edges'])}"


def landing_table(rows: list[dict], meta: dict) -> dict[str, list[int]]:
    """[balls, singles, doubles, triples, homers] per landing bin, at both levels, over
    balls in play that weren't bunts. A homer counts at its landing spot, which is past
    the wall even when it came down on a structure."""
    out: dict[str, list[int]] = {}
    for r in rows:
        if r["pa_outcome"] not in BALLS_IN_PLAY or (r.get("swing_type") or r.get("swing")) in BUNT_SWINGS:
            continue
        keys = landing_keys(meta, r.get("landing_x"), r.get("landing_z"), r.get("hang_time"))
        for k in keys or ():
            if k is None:
                continue
            t = out.setdefault(k, [0, 0, 0, 0, 0])
            t[0] += 1
            if r["pa_outcome"] in HITS:
                t[HITS[r["pa_outcome"]]] += 1
    return out


def _xba_cell(c: Counter) -> dict:
    """Rates per ball in one xBA cell: hits, total bases, and each hit type."""
    n = c["n"]
    return {"n": n, "h_rate": sum(c[o] for o in HITS) / n, "tb_rate": sum(c[o] * tb for o, tb in HITS.items()) / n,
            **{key: c[o] / n for o, key in HIT_RATES.items()}}


def _fip_weights(lw: dict[str, float], bat: dict) -> tuple[float, float, float]:
    """FIP's HR, walk and strikeout weights from run values: 9 × (the event's run value
    minus an average ball in play's), the way MLB's 13, 3 and -2 were derived. Rio's
    balls in play fall for hits far more often, so a strikeout is worth more there."""
    outs = bat.get("AB", 0) - bat.get("H", 0) - bat.get("K", 0) + bat.get("SF", 0)
    counts = {"1B": bat.get("1B", 0), "2B": bat.get("2B", 0), "3B": bat.get("3B", 0), "OUT": outs}
    n = sum(counts.values())
    if n <= 0 or any(k not in lw for k in ("HR", "BB", "K", *counts)):
        return FIP_WEIGHTS
    bip = sum(c * lw[k] for k, c in counts.items()) / n
    return tuple(round(9 * (lw[k] - bip), 2) for k in ("HR", "BB", "K"))


def fip_weights(b: Baselines | None) -> tuple[float, float, float]:
    """FIP weights for a pool (MLB's until it has run values)."""
    return _fip_weights(b.linear_weights, b.league.get("batting") or {}) if b else FIP_WEIGHTS


def fip_constant(pit: dict, weights: tuple[float, float, float]) -> float | None:
    """The constant that puts a league's FIP on its ERA."""
    line = pitching_line(pit, None)
    raw = fip_raw(pit, weights)
    return line["ERA"] - raw if line["ERA"] is not None and raw is not None else None


def scoring(games: list[tuple[dict, list[dict]]]) -> tuple[float | None, int]:
    """Runs still to come from the start of an inning (no outs, bases empty: the state
    win probability starts each half from), averaged over these games, with the number
    of complete half-innings. Runs are capped at RUN_CAP like the pools' distributions."""
    samples, halves = [], 0
    for g, events in games:
        for evs, end_score in _halves(events, g):
            halves += 1
            samples += [min(RUN_CAP, end_score - e[f"{e['batting_team']}_score"]) for e in evs
                        if e["pa_end"] and e["outs"] == 0 and e["base_state_before"] == 0]
    return (sum(samples) / len(samples) if samples else None), halves


def _mean(dist: list[float]) -> float:
    return sum(r * p for r, p in enumerate(dist))


def tilt(dist: list[float], theta: float) -> list[float]:
    """Exponentially tilt a runs distribution: p(r) ∝ p(r)·e^(θr). θ > 0 scores more."""
    w = [p * math.exp(theta * r) for r, p in enumerate(dist)]
    total = sum(w)
    return [x / total for x in w]


def calibrate(b: Baselines, runs: float | None, halves: int) -> Baselines:
    """`b` scoring at your games' rate: every runs-to-come distribution tilted by one θ
    so an inning starts out worth your games' runs, blended with the pool's own rate
    over SCORING_PRIOR_HALVES. One parameter keeps the pool's shape (how often innings
    are quiet or big) and moves only the level, which 20 games can already pin down."""
    base = b.run_dist.get("0:0") or DEFAULT_RUN_DIST
    if runs is None or not halves:
        return b
    pool = _mean(base)
    target = (halves * runs + SCORING_PRIOR_HALVES * pool) / (halves + SCORING_PRIOR_HALVES)
    lo, hi = -5.0, 5.0
    for _ in range(60):  # the tilted mean rises with θ
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _mean(tilt(base, mid)) < target else (lo, mid)
    theta = (lo + hi) / 2
    dists = b.run_dist or {"0:0": base}
    return replace(b, run_dist={k: tilt(v, theta) for k, v in dists.items()},
                   pool={**b.pool, "scoring": {"pool": pool, "yours": runs, "halves": halves, "used": target}})


def compute_baseline_set(conns: list[Connection], *, local_tag_sets: list[int],
                         names: dict[int, str] | None = None, min_n: int = 10) -> BaselineSet:
    """Baselines for each rule set in `local_tag_sets` (most common first) that has
    enough community games, plus the all-games pool every other set falls back to."""
    names = names or {}
    games = _games(conns)
    bs = BaselineSet(pools={ALL_POOL: compute_baselines(conns, tag_set=None, min_n=min_n)})
    for t in dict.fromkeys(normalize_tag_set(t) for t in local_tag_sets):
        if _community_count(_tagged(games, t)) >= POOL_MIN_GAMES:
            bs.pools[str(t)] = compute_baselines(conns, tag_set=t, min_n=min_n, pool_name=names.get(t),
                                                 prior=bs.pools[ALL_POOL])
            bs.tag_sets[str(t)] = str(t)
        else:
            bs.tag_sets[str(t)] = ALL_POOL
    if local_tag_sets:
        bs.default = bs.tag_sets[str(normalize_tag_set(local_tag_sets[0]))]
    return bs


def _park_factors(games: list[dict]) -> dict[str, float]:
    """Runs per inning at each stadium relative to the pool, regressed toward 1.

    Both teams bat in every park, so no MLB-style halving. Stadiums with fewer than
    PARK_MIN_GAMES games are left out (treated as neutral).
    """
    def rpi(gs):
        inn = sum(g["innings_played"] or 0 for g in gs)
        return sum(g["away_score"] + g["home_score"] for g in gs) / inn if inn else None

    league = rpi(games)
    by_park: dict[str, list[dict]] = defaultdict(list)
    for g in games:
        if g.get("stadium"):
            by_park[g["stadium"]].append(g)
    out = {}
    for park, gs in by_park.items():
        if len(gs) < PARK_MIN_GAMES or not league:
            continue
        raw = rpi(gs) / league
        out[park] = (len(gs) * raw + PARK_SHRINK_GAMES) / (len(gs) + PARK_SHRINK_GAMES)
    return out


def launch_deg(raw: float) -> float:
    """Rio vertical angle (4096 per turn, negatives wrapped) -> degrees above level."""
    a = raw - ANGLE_UNITS if raw > ANGLE_UNITS / 2 else raw
    return a * 360 / ANGLE_UNITS


def angle_bin(meta: dict, raw_angle: float) -> int:
    """Launch-angle bin (meta bounds in degrees) for a raw Rio vertical angle."""
    bins = meta.get("angle_bins", ANGLE_BINS)
    span = (meta["angle_max"] - meta["angle_min"]) or 1
    return min(bins - 1, max(0, int((launch_deg(raw_angle) - meta["angle_min"]) / span * bins)))


def angle_bounds(meta: dict, abin: int) -> tuple[float, float]:
    bins = meta.get("angle_bins", ANGLE_BINS)
    step = (meta["angle_max"] - meta["angle_min"]) / bins
    return meta["angle_min"] + abin * step, meta["angle_min"] + (abin + 1) * step


def power_bin(power: float) -> int:
    return int(power // POWER_BIN) * POWER_BIN


def xba_key(b: Baselines, contact_type, power: float, angle: float) -> str:
    return f"{contact_type}:{power_bin(power)}:{angle_bin(b.xba_meta, angle)}"


def xba_lookup(b: Baselines | None, contact_type, power, angle) -> dict | None:
    if not b or b.xba_meta.get("angle_unit") != "deg" or power is None or angle is None:
        return None  # no community contacts yet, or bins from an older baselines file
    return b.xba.get(xba_key(b, contact_type, power, angle))


class _Markov:
    """Exact win probability from a runs-per-half-inning distribution (Tango's model).

    Both teams score from the same distribution; the only asymmetry is that home bats
    last. Values are P(home wins) at the start of a half-inning with margin d = home - away.
    """

    def __init__(self, dist: list[float]):
        self.p = dist
        a = sum(pr * sum(dist[r + 1:]) for r, pr in enumerate(dist))
        b2 = sum(pr * pr for pr in dist)
        self.extra_tie = a / (1 - b2) if b2 < 1 else 0.5  # P(home wins) tied entering extras
        self.cache: dict[tuple[int, int, int], float] = {}

    def after_bottom(self, rem: int, d: int) -> float:
        if rem <= 0:
            return 1.0 if d > 0 else 0.0 if d < 0 else self.extra_tie
        return self.start(rem - 1, 0, d)

    def start(self, rem: int, half: int, d: int) -> float:
        if d > WP_DIFF_LIMIT:
            return 1.0
        if d < -WP_DIFF_LIMIT:
            return 0.0
        if half == 1 and rem <= 0 and d > 0:
            return 1.0  # home leads entering the last bottom half: game over
        if rem < 0 and half == 0 and d == 0:
            return self.extra_tie
        key = (rem, half, d)
        if key not in self.cache:
            if half == 0:
                v = sum(pr * self.start(rem, 1, d - r) for r, pr in enumerate(self.p))
            else:
                v = sum(pr * self.after_bottom(rem, d + r) for r, pr in enumerate(self.p))
            self.cache[key] = v
        return self.cache[key]


_MARKOV: dict[tuple, _Markov] = {}


def _markov(b: Baselines | None) -> _Markov:
    dist = tuple((b.run_dist.get("0:0") if b else None) or DEFAULT_RUN_DIST)
    if dist not in _MARKOV:
        _MARKOV[dist] = _Markov(list(dist))
    return _MARKOV[dist]


def win_prob(b: Baselines | None, *, innings_selected: int, inning: int, half: int, outs: int,
             base_state: int, diff: int) -> float:
    """Home team's win probability in any game state.

    Mid-inning states average the next half-inning's start over the community
    distribution of runs still to come from this outs/bases state, so a hit always
    helps and an inning-ending out never helps the batting team.
    """
    m = _markov(b)
    rem = innings_remaining(innings_selected, inning)
    dist = (b.run_dist.get(f"{outs}:{base_state}") if b else None)
    if dist is None:
        dist = m.p if (outs, base_state) == (0, 0) else [1.0]
    if half == 0:
        return sum(pr * m.start(rem, 1, diff - r) for r, pr in enumerate(dist) if pr)
    return sum(pr * m.after_bottom(rem, diff + r) for r, pr in enumerate(dist) if pr)


def save(bs: BaselineSet, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": 2, **asdict(bs)}))
    os.replace(tmp, path)  # readers never see a half-written file


def _baselines_from(d: dict) -> Baselines:
    d = {**d, "weights": Weights(**d["weights"])}
    known = {f.name for f in fields(Baselines)}
    return Baselines(**{k: v for k, v in d.items() if k in known})  # files from older versions


def load(path: Path) -> BaselineSet | None:
    if not path.exists():
        return None
    d = json.loads(path.read_text())
    if "pools" not in d:  # single-pool file written before per-rule-set baselines
        return BaselineSet(pools={ALL_POOL: _baselines_from(d)})
    return BaselineSet(pools={k: _baselines_from(v) for k, v in d["pools"].items()},
                       tag_sets=d.get("tag_sets", {}), default=d.get("default", ALL_POOL))
