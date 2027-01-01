"""Pure stat functions. Zero denominators give None, never NaN."""

import math
from dataclasses import asdict, dataclass

BAT_KEYS = ("PA", "AB", "H", "1B", "2B", "3B", "HR", "BB", "HBP", "K", "SF", "SH")
FIP_WEIGHTS = (13.0, 3.0, -2.0)  # MLB's HR, walk and strikeout weights, until a pool has its own
PITCH_KEYS = ("outs", "R", "ER", "H", "BB", "HBP", "K", "HR", "pitches", "star_pitches", "BF")


def _div(a: float, b: float) -> float | None:
    return a / b if b else None


def logit(p: float) -> float:
    return math.log(p / (1 - p))


def logistic(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def auc(pairs: list[tuple[float, int]]) -> float | None:
    """Area under the ROC curve for predictions p of outcomes y (0/1): the chance a random
    y = 1 got a higher p than a random y = 0, ties counting half (rank-sum)."""
    n1 = sum(y for _, y in pairs)
    n0 = len(pairs) - n1
    if not n1 or not n0:
        return None
    order = sorted(range(len(pairs)), key=lambda i: pairs[i][0])
    rank = [0.0] * len(pairs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and pairs[order[j + 1]][0] == pairs[order[i]][0]:
            j += 1
        for k in range(i, j + 1):
            rank[order[k]] = (i + j) / 2 + 1
        i = j + 1
    r1 = sum(r for r, (_, y) in zip(rank, pairs) if y)
    return (r1 - n1 * (n1 + 1) / 2) / (n1 * n0)


def logit_offset(pairs: list[tuple[float, int]], prior_sd: float) -> float:
    """The shift d on the logit scale that best fits outcomes y (0/1) to predictions p,
    under a normal(0, prior_sd) prior on d, so few balls leave it near 0 (MAP by Newton)."""
    logits = [logit(min(1 - 1e-4, max(1e-4, p))) for p, _ in pairs]
    d = 0.0
    for _ in range(30):
        grad, hess = -d / prior_sd ** 2, -1 / prior_sd ** 2
        for lp, (_, y) in zip(logits, pairs):
            q = logistic(lp + d)
            grad += y - q
            hess -= q * (1 - q)
        step = grad / hess
        d -= step
        if abs(step) < 1e-10:
            break
    return d


@dataclass
class Weights:
    """Linear weights on the OBP scale (out = 0)."""

    bb: float
    hbp: float
    single: float
    double: float
    triple: float
    hr: float
    scale: float = 1.0
    source: str = "default"

    @classmethod
    def default(cls) -> "Weights":
        # MLB-style weights, used until community baselines exist.
        return cls(0.69, 0.72, 0.89, 1.27, 1.62, 2.10, 1.0, "default")

    def to_dict(self) -> dict:
        return asdict(self)


def batting_line(c: dict, weights: Weights | None = None) -> dict:
    c = {k: c.get(k, 0) or 0 for k in BAT_KEYS}
    tb = c["1B"] + 2 * c["2B"] + 3 * c["3B"] + 4 * c["HR"]
    avg = _div(c["H"], c["AB"])
    obp = _div(c["H"] + c["BB"] + c["HBP"], c["AB"] + c["BB"] + c["HBP"] + c["SF"])
    slg = _div(tb, c["AB"])
    out = dict(c)
    out.update(
        AVG=avg,
        OBP=obp,
        SLG=slg,
        OPS=obp + slg if obp is not None and slg is not None else None,
        ISO=slg - avg if slg is not None and avg is not None else None,
        BABIP=_div(c["H"] - c["HR"], c["AB"] - c["K"] - c["HR"] + c["SF"]),
        K_pct=_div(c["K"], c["PA"]),
        AB_HR=_div(c["AB"], c["HR"]),  # at-bats per homer: lower = more power
        BB_pct=_div(c["BB"], c["PA"]),
        wOBA=None,
    )
    if weights:
        w = weights
        num = (w.bb * c["BB"] + w.hbp * c["HBP"] + w.single * c["1B"] + w.double * c["2B"]
               + w.triple * c["3B"] + w.hr * c["HR"])
        raw = _div(num, c["AB"] + c["BB"] + c["SF"] + c["HBP"])
        out["wOBA"] = raw * w.scale if raw is not None else None
    return out


def fip_raw(c: dict, weights: tuple[float, float, float] = FIP_WEIGHTS) -> float | None:
    """FIP before its constant: (wHR·HR + wBB·(BB + HBP) + wK·K) / IP."""
    ip = c["outs"] / 3
    hr, bb, k = weights
    return (hr * c["HR"] + bb * (c["BB"] + c["HBP"]) + k * c["K"]) / ip if ip else None


def pitching_line(c: dict, fip_const: float | None, game_innings: float = 9,
                  fip_weights: tuple[float, float, float] = FIP_WEIGHTS) -> dict:
    c = {k: c.get(k, 0) or 0 for k in PITCH_KEYS}
    ip = c["outs"] / 3
    era = _div(9 * c["ER"], ip)
    fip = None
    if ip and fip_const is not None:
        fip = fip_raw(c, fip_weights) + fip_const
    out = dict(c)
    out.update(
        IP=ip,
        ERA=era,
        ERA_g=_div(game_innings * c["ER"], ip),
        WHIP=_div(c["H"] + c["BB"], ip),
        K9=_div(9 * c["K"], ip),
        BB9=_div(9 * c["BB"], ip),
        HR9=_div(9 * c["HR"], ip),
        RA9=_div(9 * c["R"], ip),
        K_pct=_div(c["K"], c["BF"]),
        BB_pct=_div(c["BB"], c["BF"]),
        K_BB_pct=_div(c["K"] - c["BB"], c["BF"]),
        # The box has no sacrifices against, so balls in play here include them.
        BABIP=_div(c["H"] - c["HR"], c["BF"] - c["K"] - c["HR"] - c["BB"] - c["HBP"]),
        # Runners left on: (H + BB + HBP − R) / (H + BB + HBP − 1.4 HR), FanGraphs' LOB%. The
        # 1.4 HR is an estimate, so a few baserunners can put it past 100% (or under 0): None then.
        LOB_pct=_rate01(_div(c["H"] + c["BB"] + c["HBP"] - c["R"], c["H"] + c["BB"] + c["HBP"] - 1.4 * c["HR"])),
        FIP=fip,
        pitches_per_out=_div(c["pitches"], c["outs"]),
    )
    return out


def _rate01(x: float | None) -> float | None:
    """A share that has to be 0-100%, or None when an estimate puts it outside."""
    return x if x is not None and 0 <= x <= 1 else None


def shrink(x: float | None, n: float, league: float | None, k: float) -> float | None:
    """Regress a rate toward the league value: (n·x + k·league)/(n + k)."""
    if x is None or league is None:
        return None
    return (n * x + k * league) / (n + k)


def wrc_plus(woba: float | None, pa: float, *, lg_woba: float | None, woba_scale: float | None,
             lg_r_per_pa: float | None, park_factor: float = 1.0) -> float | None:
    """Park-adjusted weighted runs created, 100 = league average (FanGraphs formula).

    wRAA/PA = (wOBA - lgwOBA) / wOBA scale; the park term removes the runs the
    batter's parks gave (PF > 1) or took away (PF < 1).
    """
    if woba is None or not pa or lg_woba is None or not woba_scale or not lg_r_per_pa:
        return None
    wraa_pa = (woba - lg_woba) / woba_scale
    return 100 * (wraa_pa + lg_r_per_pa + (lg_r_per_pa - park_factor * lg_r_per_pa)) / lg_r_per_pa


def box_batting_counts(rows) -> dict:
    """Sum char_games rows (sqlite Rows or dicts) into batting_line input."""
    c = dict.fromkeys(BAT_KEYS, 0)
    for r in rows:
        c["AB"] += r["at_bats"]
        c["H"] += r["hits"]
        c["1B"] += r["singles"]
        c["2B"] += r["doubles"]
        c["3B"] += r["triples"]
        c["HR"] += r["homeruns"]
        c["BB"] += r["walks_bb"]
        c["HBP"] += r["walks_hbp"]
        c["K"] += r["strikeouts"]
        c["SF"] += r["sac_flys"]
        c["SH"] += r["successful_bunts"]
    c["PA"] = c["AB"] + c["BB"] + c["HBP"] + c["SF"]
    return c


def box_pitching_counts(rows) -> dict:
    c = dict.fromkeys(PITCH_KEYS, 0)
    for r in rows:
        c["outs"] += r["outs_pitched"]
        c["R"] += r["runs_allowed"]
        c["ER"] += r["earned_runs"]
        c["H"] += r["hits_allowed"]
        c["BB"] += r["batters_walked"]
        c["HBP"] += r["batters_hit"]
        c["K"] += r["strikeouts_pitched"]
        c["HR"] += r["hrs_allowed"]
        c["pitches"] += r["pitches_thrown"]
        c["star_pitches"] += r["star_pitches_thrown"]
        c["BF"] += r["batters_faced"]
    return c
