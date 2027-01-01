"""Read-only audits of choices made elsewhere. They are meant for the community data on
the Mac (`rio audit ... --db community`); on your games alone they are a smoke test.

- cutoffs: batted.py's ground-ball call against Rio's own record of how the out was made.
- re24: run expectancy should rise with every runner added and fall with every out.
- parks: park factors as the pool builds them (runs per inning at a park vs everywhere)
  against matched ones (each player's runs at a park vs the same player elsewhere).
- shrinkage: how many PA (or outs) of league average each character's rates need,
  estimated from the spread between characters by the method of moments.
"""

import math
import sqlite3
from collections import defaultdict

from . import batted
from .baselines import PARK_MIN_GAMES, PARK_SHRINK_GAMES, BaselineSet, _halves, launch_deg
from .queries import SHRINK_OUTS, SHRINK_PA
from .stats import Weights, batting_line, box_batting_counts

GROUND_ANGLES = [float(a) for a in range(0, 21)]  # GROUND_ANGLE candidates (degrees)
GROUND_PEAKS = [x / 4 for x in range(4, 25)]  # GROUND_PEAK candidates: 1.0 to 6.0
GRID_TOP = 5
SHRINK_MIN_PA = 30  # characters with fewer PA (or outs) are left out of the spread
SHRINK_MIN_OUTS = 30
BASES = {0: "empty", 1: "1B", 2: "2B", 3: "1B 2B", 4: "3B", 5: "1B 3B", 6: "2B 3B", 7: "loaded"}


def _air_ground(conn: sqlite3.Connection) -> list[dict]:
    """Outs and fielder's choices on swung balls with a launch angle, each labelled
    caught in the air (True) or not (False) by the play itself (batted._caught): the
    batter's out type where the file has it, else Rio's result for the PA."""
    rows = conn.execute(
        "SELECT e.pa_outcome, e.result_of_ab, e.swing, c.swing_type, c.vert_angle, c.max_height, "
        "c.landing_x, c.landing_z, c.secondary_result, r.out_type FROM events e "
        "JOIN contacts c USING (game_id, event_num) "
        "LEFT JOIN runners r ON r.game_id = e.game_id AND r.event_num = e.event_num AND r.slot = 'batter' "
        "WHERE e.pa_end = 1 AND e.pa_outcome IN ('OUT', 'SF', 'FC') AND c.vert_angle IS NOT NULL")
    out = []
    for r in map(dict, rows):
        if (r["swing_type"] or r["swing"]) in batted.BUNT_SWINGS:
            continue
        result = r["result_of_ab"] if r["result_of_ab"] not in (None, "None") else r["secondary_result"]
        caught = batted._caught(r["pa_outcome"], result, r["out_type"])
        if caught is None:
            continue
        x, z = r["landing_x"], r["landing_z"]
        out.append({"launch": launch_deg(r["vert_angle"]), "peak": r["max_height"],
                    "distance": math.hypot(x, z) if x is not None and z is not None else None, "air": caught})
    return out


def _ground(launch: float, peak: float | None, angle: float, top: float) -> bool:
    return launch < angle and peak is not None and peak < top


def cutoffs(conn: sqlite3.Connection) -> dict:
    """How often batted.flight's ground-ball call matches the play (caught = in the air,
    forced or tagged = on the ground), by flight type, and the GROUND_ANGLE x GROUND_PEAK
    pairs that would match best. LINE_ANGLE and the pop-up cutoffs can't be checked this
    way: liners, fly balls and pop-ups are all caught in the air."""
    balls = _air_ground(conn)
    matrix: dict[str, dict[str, int]] = defaultdict(lambda: {"air": 0, "ground": 0})
    for b in balls:
        matrix[batted.flight(b["launch"], b["peak"], b["distance"])]["air" if b["air"] else "ground"] += 1

    def agree(angle, top):
        return sum(_ground(b["launch"], b["peak"], angle, top) != b["air"] for b in balls) / len(balls)

    grid = sorted(({"ground_angle": a, "ground_peak": p, "agreement": agree(a, p)}
                   for a in GROUND_ANGLES for p in GROUND_PEAKS) if balls else [],
                  key=lambda r: (-r["agreement"], abs(r["ground_angle"] - batted.GROUND_ANGLE)
                                 + abs(r["ground_peak"] - batted.GROUND_PEAK)))
    return {
        "balls": len(balls),
        "air": sum(b["air"] for b in balls),
        "current": {"ground_angle": batted.GROUND_ANGLE, "ground_peak": batted.GROUND_PEAK,
                    "agreement": agree(batted.GROUND_ANGLE, batted.GROUND_PEAK) if balls else None},
        "by_flight": [{"flight": k, **v} for k, v in sorted(matrix.items(), key=lambda kv: str(kv[0]))],
        "rows": grid[:GRID_TOP],
    }


def _monotone(re: dict[str, float], n: dict[str, int] | None) -> list[dict]:
    """Every pair of states where adding a runner lowers run expectancy, or adding an
    out doesn't lower it."""
    out = []

    def row(kind, a, b):
        return {"kind": kind, "from": a, "to": b, "re_from": re[a], "re_to": re[b], "size": re[b] - re[a],
                "n_from": n.get(a) if n else None, "n_to": n.get(b) if n else None}

    for outs in range(3):
        for bases in range(8):
            a = f"{outs}:{bases}"
            if a not in re:
                continue
            for more in range(8):
                b = f"{outs}:{more}"
                if more != bases and more & bases == bases and b in re and re[b] < re[a]:
                    out.append(row("runner", a, b))
            b = f"{outs + 1}:{bases}"
            if outs < 2 and b in re and re[b] >= re[a]:
                out.append(row("out", a, b))
    for r in out:
        for k in ("from", "to"):
            outs, bases = r[k].split(":")
            r[k] = f"{outs} out, {BASES[int(bases)]}"
    return out


def _re24_counts(conn: sqlite3.Connection) -> tuple[dict[str, float], dict[str, int]]:
    """Run expectancy and PA count per outs:bases state over every game in `conn`,
    built the way baselines.compute_baselines builds a pool's."""
    samples: dict[str, list[int]] = defaultdict(list)
    for g in map(dict, conn.execute("SELECT * FROM games")):
        events = [dict(r) for r in conn.execute(
            "SELECT * FROM events WHERE game_id = ? ORDER BY event_num", (g["game_id"],))]
        for evs, end_score in _halves(events, g):
            for e in evs:
                if e["pa_end"]:
                    samples[f"{e['outs']}:{e['base_state_before']}"].append(end_score - e[f"{e['batting_team']}_score"])
    return {k: sum(v) / len(v) for k, v in samples.items()}, {k: len(v) for k, v in samples.items()}


def re24(conn: sqlite3.Connection, bs: BaselineSet | None) -> dict:
    """Ordering violations in each loaded pool's RE24 (with PA counts where the pool
    stores them) and in RE24 rebuilt from `conn` with its counts."""
    rows = []
    for key, b in (bs.pools.items() if bs else []):
        rows += [{"source": f"pool {key}", **v} for v in _monotone(b.re24, b.re24_n or None)]
    re, n = _re24_counts(conn)
    rows += [{"source": "db", **v} for v in _monotone(re, n)]
    return {"pools": sorted(bs.pools) if bs else [], "db_pa": sum(n.values()),
            "thinnest": sorted(n.items(), key=lambda kv: kv[1])[:3], "rows": rows}


def _rpi(runs: float, innings: float) -> float | None:
    return runs / innings if innings else None


def parks(conn: sqlite3.Connection) -> dict:
    """Park factors two ways, from the same games. `pool` is how baselines builds them:
    runs per inning (both teams) at the park over runs per inning everywhere, regressed
    toward 1 over PARK_SHRINK_GAMES (`pool_raw` before that). `matched` compares each
    player's runs per inning at the park with the same player's elsewhere, weighted by
    n_here·n_else/(n_here + n_else) games, so it measures the park, not who picks it."""
    games = [dict(r) for r in conn.execute("SELECT * FROM games WHERE stadium IS NOT NULL")]
    total = [0, 0]
    by_park: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])  # runs, innings, games
    by_player: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    for g in games:
        runs, inn = g["away_score"] + g["home_score"], g["innings_played"] or 0
        total[0] += runs
        total[1] += inn
        for t in (by_park[g["stadium"]], *(by_player[p][g["stadium"]] for p in {g["away_player"], g["home_player"]})):
            t[0] += runs
            t[1] += inn
            t[2] += 1
    league = _rpi(*total)
    rows = []
    for park, (runs, inn, n) in sorted(by_park.items()):
        raw = _rpi(runs, inn) / league if league and inn else None
        num = den = 0.0
        players = 0
        for at in by_player.values():
            here = at.get(park)
            else_runs, else_inn, else_n = (sum(v[i] for p, v in at.items() if p != park) for i in range(3))
            if not here or not here[1] or not else_inn or not else_runs:
                continue
            w = here[2] * else_n / (here[2] + else_n)
            num += w * _rpi(here[0], here[1]) / _rpi(else_runs, else_inn)
            den += w
            players += 1
        rows.append({
            "park": park, "games": n, "pool_raw": raw,
            "pool": (n * raw + PARK_SHRINK_GAMES) / (n + PARK_SHRINK_GAMES) if raw and n >= PARK_MIN_GAMES else None,
            "matched": num / den if den else None, "players": players,
        })
    return {"games": len(games), "players": len(by_player), "rows": rows}


def _spread(xs: list[tuple[float, float]], noise_per: float) -> dict:
    """Method of moments for one rate: observed variance across characters = true
    variance + noise_per / n. k = noise_per / true variance is how many trials of
    league average the rate's shrinkage (stats.shrink) should add."""
    m = len(xs)
    if m < 3:
        return {"k": None, "chars": m, "trials": sum(n for _, n in xs)}
    mean = sum(x for x, _ in xs) / m
    var_obs = sum((x - mean) ** 2 for x, _ in xs) / (m - 1)
    var_noise = sum(noise_per / n for _, n in xs) / m
    var_true = var_obs - var_noise
    return {"k": noise_per / var_true if var_true > 0 else None, "chars": m, "trials": sum(n for _, n in xs),
            "sd_obs": math.sqrt(var_obs), "sd_noise": math.sqrt(var_noise),
            "sd_true": math.sqrt(var_true) if var_true > 0 else 0.0}


def shrinkage(conn: sqlite3.Connection, weights: Weights | None = None) -> dict:
    """k for each regressed rate (stats.shrink), estimated from the characters in `conn`
    against queries.SHRINK_PA (AVG, OBP, HR rate, wOBA) and SHRINK_OUTS (ERA, per out).
    Binomial noise for the rates, a per-PA wOBA variance for wOBA, Poisson for earned
    runs per out. k is None when characters spread no more than noise does."""
    w = weights or Weights.default()
    by_char: dict[str, list[dict]] = defaultdict(list)
    for r in conn.execute("SELECT * FROM char_games"):
        by_char[r["char"]].append(dict(r))
    bats = {c: box_batting_counts(rows) for c, rows in by_char.items()}
    lg = box_batting_counts([r for rows in by_char.values() for r in rows])
    lg_line = batting_line(lg, w)
    hitters = {c: b for c, b in bats.items() if b["PA"] >= SHRINK_MIN_PA}

    def rate(num, den):
        return [(num(b) / den(b), den(b)) for b in hitters.values() if den(b)]

    def binom(p):
        return p * (1 - p) if p is not None else 0.0

    def pa(b):
        return b["PA"]

    vals = {"BB": w.bb, "HBP": w.hbp, "1B": w.single, "2B": w.double, "3B": w.triple, "HR": w.hr}
    freq = {k: lg[k] / lg["PA"] for k in vals} if lg["PA"] else {}
    mean_v = sum(freq[k] * v for k, v in vals.items()) if freq else 0.0
    woba_var = (sum(freq[k] * v * v for k, v in vals.items()) - mean_v ** 2) * w.scale ** 2 if freq else 0.0
    rows = [
        {"stat": "AVG", "current": SHRINK_PA, **_spread(rate(lambda b: b["H"], lambda b: b["AB"]), binom(lg_line["AVG"]))},
        {"stat": "OBP", "current": SHRINK_PA, **_spread(rate(lambda b: b["H"] + b["BB"] + b["HBP"], pa),
                                                        binom(lg_line["OBP"]))},
        {"stat": "HR_rate", "current": SHRINK_PA, **_spread(rate(lambda b: b["HR"], pa),
                                                            binom(lg["HR"] / lg["PA"] if lg["PA"] else None))},
        {"stat": "wOBA", "current": SHRINK_PA, **_spread(
            [(batting_line(b, w)["wOBA"], b["PA"]) for b in hitters.values()], woba_var)},
    ]
    pit = {c: (sum(r["earned_runs"] for r in rs), sum(r["outs_pitched"] for r in rs)) for c, rs in by_char.items()}
    lam = sum(er for er, _ in pit.values()) / max(1, sum(o for _, o in pit.values()))
    rows.append({"stat": "ERA (ER per out)", "current": SHRINK_OUTS,
                 **_spread([(er / o, o) for er, o in pit.values() if o >= SHRINK_MIN_OUTS], lam)})
    return {"characters": len(by_char), "hitters": len(hitters), "rows": rows}
