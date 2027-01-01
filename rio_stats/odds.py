"""How likely each plate appearance's outcome was, and what it would have meant had it
gone the other way. Pure functions over a game's plays and its baselines.

- Balls in play: from community balls with the same contact type, power and launch
  angle (an xBA cell), the chance of what happened: of a hit for a single, of that many
  bases or more for an extra-base hit (for a homer, of leaving the yard), and of not
  being a hit for an out.
- Characters: how often each character homers or strikes out across the community,
  regressed toward the league for small samples. A strikeout's odds are the batter's
  rate; a homer's stay the ball's, with the batter's rate as a second bar for a long shot.
- What if: win probability had a hit been caught (runners hold) or an out fallen in (the
  cell's most likely hit), and the win probability a ball in play was expected to leave,
  over every way balls like it end: an out, a single, a double, a triple or a homer.

Where a ball came down (spray, distance, hang time) says more than how it left the bat,
so when the pool has a landing table a ball's rates come from its landing bin instead
(`model` "landing", else "cell"): each level is blended with the one above it, ending
at the ball's xBA cell (landing_cell), then shifted for who was fielding (shift).

`attach` adds `odds` to each play: {xba, cell_n, trusted, model, p, tier, kind, label,
style, why, callouts, alt, x_wpa_home, stakes, score}. `p` is how likely what happened was;
`tier` puts a trusted ball's odds in words; `kind` (lucky, robbed, long_shot, fooled)
is set when it was unlikely enough to call out; `alt` is the other way it could have
gone, with its home win probability; `score` ranks plays for the spotlight.

Every threshold lives here, and story.py's achievements use the same bars.
"""

import math

from .baselines import HIT_RATES, Baselines, landing_keys, win_prob, xba_lookup
from .stats import logistic, logit

HITS = {"1B": 1, "2B": 2, "3B": 3, "HR": 4}
OUTS_IN_PLAY = {"OUT", "SF", "FC"}
BALLS_IN_PLAY = set(HITS) | OUTS_IN_PLAY | {"ROE"}
MIN_CELL_N = 20  # balls in an xBA cell before its odds are trusted for a callout, a tier or luck
CALL_P = 0.10  # what happened was a 1-in-10 shot or longer: call it out
ROBBED_XBA = 1 - CALL_P  # so an out is a robbery on a ball that's a hit 90% of the time
# Character rates sit in a narrow band, so these are set from the community's spread
# (char_rates, rule set 79): about the bottom tenth of the cast qualifies.
LONG_SHOT_RATE = 1 / 160  # a homer by a character who goes deep this rarely per trip...
FOOLED_RATE = 0.088  # a strikeout of a character who fans this rarely (1 in 11.4 trips)
# Achievements (story.ACHIEVEMENTS) are at least as strict as the callouts they come from.
LUCKY_BREAK_P = CALL_P / 2  # a lucky hit at 1 in 20 or longer
ROBBERY_XBA = ROBBED_XBA  # every robbery
# Odds in words, by the chance of what happened on a trusted ball. Below CALL_P a
# callout's kind says it.
EXPECTED_P = 0.5
TOSS_UP_P = 0.25
LUCK_Z = 2.0  # hits this many standard deviations off expected are luck, not noise
CHAR_SHRINK_PA = 100
LANDING_MIN_N = MIN_CELL_N  # balls a landing bin needs before it is used at all
LANDING_PRIOR_N = 10  # each landing level is blended with the one above it as this many balls

# What a ball has to do for each hit, in the why: "only 6% of balls hit like that ..."
HIT_WHY = {"1B": "fall in", "2B": "go for extra bases", "3B": "go for three bases or more", "HR": "go for a homer"}
OUTCOME = {n: o for o, n in HITS.items()}


def char_rates(b: Baselines | None) -> dict[str, dict[str, float]]:
    """Each character's community HR and K rate per plate appearance, regressed toward
    the league over CHAR_SHRINK_PA."""
    if not b or not b.league.get("chars"):
        return {}
    lg = b.league["batting"]
    if not lg.get("PA"):
        return {}
    league = {k: lg[k] / lg["PA"] for k in ("HR", "K")}
    out = {}
    for char, line in b.league["chars"].items():
        bat = line["batting"]
        out[char] = {k: (bat[k] + CHAR_SHRINK_PA * league[k]) / (bat["PA"] + CHAR_SHRINK_PA) for k in ("HR", "K")}
    return out


def state_wp(b: Baselines | None, innings_selected: int, inning: int, half: int, outs: int, bases: int,
             diff: int) -> float:
    """Home win probability in a state a play could have left, game endings included."""
    last = inning >= innings_selected
    if half == 1 and last and diff > 0:
        return 1.0  # home ahead in the last bottom half: walked off
    if outs >= 3:
        if half == 0:
            if last and diff > 0:
                return 1.0
            half = 1
        elif last and diff:
            return 1.0 if diff > 0 else 0.0
        else:
            inning, half = inning + 1, 0
        outs, bases = 0, 0
    return win_prob(b, innings_selected=innings_selected, inning=inning, half=half, outs=outs,
                    base_state=bases, diff=diff)


def advance(bases: int, n: int) -> tuple[int, int]:
    """The batter reaches base n (4 = home) on a hit; runners in scoring position score
    and a runner on first goes station to station on a single, to third on a double.
    Returns the new base bitmask and the runs that scored."""
    if n >= 3:
        return (0 if n == 4 else 4), bin(bases).count("1") + (n == 4)
    runs = bin(bases & 6).count("1")  # runners on 2nd and 3rd
    out = 1 << (n - 1)
    if bases & 1:
        out |= 2 if n == 1 else 4
    return out, runs


def _exact(cell: dict) -> bool:
    return all(cell.get(k) is not None for k in HIT_RATES.values())


def hit_mix(cell: dict) -> dict[str, float]:
    """Each hit type's chance per ball in an xBA cell (they sum to its hit rate).

    Cells from baselines computed before per-type rates have only hits and total bases
    (and maybe homers): their hits are split between the two hit types either side of
    the bases per hit, which keeps both totals.
    """
    if _exact(cell):
        return {o: cell[k] for o, k in HIT_RATES.items()}
    mix = dict.fromkeys(HITS, 0.0)
    h, tb, top = cell["h_rate"], cell["tb_rate"], 4
    if cell.get("hr_rate") is not None:
        mix["HR"] = cell["hr_rate"]
        h, tb, top = h - mix["HR"], tb - 4 * mix["HR"], 3
    if h > 1e-9:
        per = min(top, max(1.0, tb / h))
        lo = min(int(per), top - 1)
        mix[OUTCOME[lo]] += h * (lo + 1 - per)
        mix[OUTCOME[lo + 1]] += h * (per - lo)
    return mix


def at_least(cell: dict, bases: int) -> tuple[float, bool]:
    """The chance a ball like this goes for `bases` or more (1: any hit), and whether
    that's exact. Without per-type rates it's an upper bound from total bases: a hit of
    k or more bases is worth at least k - 1 more than a single, so it happens at most
    (TB - H) / (k - 1) per ball."""
    if bases <= 1:
        return cell["h_rate"], True
    if _exact(cell):
        return sum(cell[HIT_RATES[o]] for o, n in HITS.items() if n >= bases), True
    h, extra, hr = cell["h_rate"], cell["tb_rate"] - cell["h_rate"], cell.get("hr_rate")
    if hr is None:
        return max(0.0, min(h, extra / (bases - 1))), False
    if bases == 4:
        return hr, True
    return hr + max(0.0, min(h - hr, (extra - 3 * hr) / (bases - 1))), False


def _rates(t: list[int]) -> dict:
    n = t[0]
    by = {o: t[k] / n for o, k in HITS.items()}
    return {"n": n, "h_rate": sum(by.values()), "tb_rate": sum(by[o] * k for o, k in HITS.items()),
            **{HIT_RATES[o]: v for o, v in by.items()}}


def _blend(cell: dict, prior: dict | None) -> dict:
    """`cell`'s rates with LANDING_PRIOR_N balls of `prior`'s; `n` stays the cell's."""
    if not prior:
        return cell
    pm = hit_mix(prior)
    w = cell["n"] / (cell["n"] + LANDING_PRIOR_N)
    out = {"n": cell["n"], "h_rate": w * cell["h_rate"] + (1 - w) * prior["h_rate"],
           "tb_rate": w * cell["tb_rate"] + (1 - w) * prior["tb_rate"]}
    for o, key in HIT_RATES.items():
        out[key] = w * cell[key] + (1 - w) * pm[o]
    return out


def landing_cell(table: dict, meta: dict, contact: dict | None, cell: dict | None) -> dict | None:
    """A ball's rates from where it came down: its spray x distance bin blended toward
    its xBA cell, then its spray x distance x hang-time bin toward that. A level with
    fewer than LANDING_MIN_N balls is skipped; None when neither has enough (use the cell)."""
    if not table or not contact:
        return None
    keys = landing_keys(meta, contact.get("landing_x"), contact.get("landing_z"), contact.get("hang_time"))
    out = None
    for k in keys or ():
        t = table.get(k) if k else None
        if t and t[0] >= LANDING_MIN_N:
            out = _blend(_rates(t), out or cell)
    return out


def shift(cell: dict, offset: float) -> dict:
    """`cell` with its hit rate moved by `offset` on the logit scale (who was fielding);
    each hit type and total bases scale with it."""
    if not offset:
        return cell
    h = min(1 - 1e-4, max(1e-4, cell["h_rate"]))
    k = logistic(logit(h) + offset) / h
    return {**cell, **{key: cell[key] * k for key in ("h_rate", "tb_rate", *HIT_RATES.values())
                       if cell.get(key) is not None}}


def ball_cell(b: Baselines | None, contact: dict | None, offset: float = 0.0) -> tuple[dict | None, str | None]:
    """The rates a ball's odds come from and the model behind them: its landing bin
    when the pool has a landing table and the ball a spot ("landing"), else its xBA
    cell ("cell"); shifted by `offset` for who was fielding."""
    if not b or not contact:
        return None, None
    cell = xba_lookup(b, contact.get("contact_type"), contact.get("ball_power"), contact.get("vert_angle"))
    land = landing_cell(b.landing, b.landing_meta, contact, cell)
    use = land or cell
    return (shift(use, offset) if use else None), ("landing" if land else "cell" if cell else None)


def tier(p: float) -> str:
    """A trusted ball's odds in words: expected, toss_up, unlikely or long_odds."""
    if p <= CALL_P:
        return "long_odds"
    return "expected" if p >= EXPECTED_P else "toss_up" if p >= TOSS_UP_P else "unlikely"


def _what_if(b, g: dict, p: dict, *, hit: int | None) -> dict:
    """Home win probability had the play been a hit of `hit` bases, or (None) an out with
    the runners holding."""
    s = p["before"]
    away, home = s["score"]
    if hit:
        bases, runs = advance(s["bases"], hit)
        outs = s["outs"]
    else:
        bases, runs, outs = s["bases"], 0, s["outs"] + 1
    if p["batting_team"] == "home":
        home += runs
    else:
        away += runs
    wp = state_wp(b, g["innings_selected"] or 9, p["inning"], p["half"], outs, bases, home - away)
    return {"outcome": OUTCOME[hit] if hit else "OUT", "runs": runs, "home_wp": wp}


def _style(outcome: str, how: dict) -> str | None:
    """A single that found a hole on the ground, or dropped in from the air (not a bunt)."""
    if outcome != "1B" or how.get("bunt"):
        return None
    ball = how.get("type")
    return "seeing-eye" if ball == "ground ball" else "bloop" if ball in ("fly ball", "pop-up") else None


def _lucky_label(outcome: str, style: str | None) -> str:
    if style:
        return f"{style.capitalize()} single"
    return {"1B": "Lucky single", "2B": "Lucky double", "3B": "Lucky triple", "HR": "Lucky homer"}[outcome]


def _share(x: float, exact: bool = True) -> str:
    """"only 8%" of balls like that ("at most 8%" for a bound); "under 1%" when it rounds
    to nothing."""
    if x < 0.005:
        return "under 1%"
    return f"{'only' if exact else 'at most'} {round(x * 100)}%"


def _once_every(p: float) -> str:
    """"about once every 60 trips"."""
    return f"about once every {round(1 / p)} trips" if p > 0 else "almost never"


def play_odds(p: dict, cell: dict | None, rates: dict | None) -> dict | None:
    """How likely this play's outcome was, from the ball's xBA cell (and, for a homer or
    a strikeout, the batter's community rates); None when there's nothing to go on.
    `callouts` lists every reason it was unlikely enough to mention, the most specific
    first. Callouts need a trusted cell (or, for a strikeout, the batter's rate) and odds
    of CALL_P or longer."""
    o = p["outcome"]
    how = p.get("how") or {}
    ball = "bunt" if how.get("bunt") else how.get("type") or "ball"  # batted.py's words for the ball
    trusted = bool(cell and cell["n"] >= MIN_CELL_N)
    reasons = []  # (kind, why, called)
    if cell and o in HITS:
        prob, exact = at_least(cell, HITS[o])
        why = f"{_share(prob, exact)} of balls hit like that {HIT_WHY[o]}"
        called = trusted and prob <= CALL_P
        if rates and o == "HR":
            reasons.append(("long_shot", f"{p['batter']} homers {_once_every(rates['HR'])}, and {why}",
                            called and rates["HR"] <= LONG_SHOT_RATE))
        reasons.append(("lucky", why, called))
    elif cell:  # an out, or an error on a ball that's usually caught
        prob = 1 - cell["h_rate"]
        reasons.append(("robbed", f"a {ball} that's a hit {round(cell['h_rate'] * 100)}% of the time",
                        trusted and o in OUTS_IN_PLAY and prob <= CALL_P))
    elif rates and o == "K":
        prob = rates["K"]
        reasons.append(("fooled", f"{p['batter']} strikes out {_once_every(prob)}", prob <= FOOLED_RATE))
    else:
        return None
    style = _style(o, how)
    label = {"lucky": _lucky_label(o, style) if o in HITS else None, "robbed": "Robbed",
             "long_shot": "Long shot", "fooled": "Rare strikeout"}
    callouts = [{"kind": k, "label": label[k], "p": prob, "why": why} for k, why, called in reasons if called]
    top = callouts[0] if callouts else {"kind": None, "label": None, "why": None}
    return {"xba": cell["h_rate"] if cell else None, "cell_n": cell["n"] if cell else 0, "trusted": trusted,
            "model": None, "p": prob, "tier": tier(prob) if trusted else None, "kind": top["kind"], "label": top["label"],
            "style": style if top["kind"] == "lucky" else None, "why": top["why"], "callouts": callouts,
            "alt": None, "x_wpa_home": None, "stakes": None, "score": None}


def score(p: dict, odds: dict) -> tuple[float, float]:
    """How much a play's odds deserve the spotlight: (stakes, score).

    `stakes` is how far apart the two ways it could have gone leave the game: |home WP
    after the play - home WP had it gone the other way (`alt`)|. When the play and its
    what-if pull opposite ways, as they do for a lucky hit or a robbery, that's |WPA| +
    |the what-if's WPA|. A strikeout has no what-if, so its stakes are its |WPA|.

    `score` is the play's surprisal times its stakes: -ln(p) * stakes. A 1-in-10 robbery
    that moved nothing scores 0; a 1-in-5 bloop that swung the game 30% outscores a
    1-in-50 one that swung it 5%. p is floored at 1 / (balls in the cell + 1), so a
    ball no community ball like it has matched doesn't score without bound.
    """
    alt = odds.get("alt")
    stakes = abs(p["after"]["home_wp"] - alt["home_wp"]) if alt else abs(p["wpa_home"])
    floor = 1 / (odds["cell_n"] + 1) if odds["cell_n"] else 1e-3
    return stakes, -math.log(max(odds["p"], floor)) * stakes


def attach(g: dict, plays: list[dict], contacts_by_ev: dict[int, dict], b: Baselines | None,
           offsets: dict[str, float] | None = None) -> None:
    """Add `odds` to each play (None when nothing is known about its chances). `offsets`
    shifts the landing model by fielding team ("away"/"home"; see shift)."""
    rates = char_rates(b)
    for p in plays:
        c = contacts_by_ev.get(p["event_num"])
        fielding = "home" if p["batting_team"] == "away" else "away"
        cell, model = ball_cell(b, c, (offsets or {}).get(fielding, 0.0))
        if p["outcome"] not in BALLS_IN_PLAY or (p.get("how") or {}).get("bunt"):
            cell, model = None, None  # strikeouts with a foul tip, bunts (a bunt single is a 1B now): no swing cell fits
        odds = play_odds(p, cell, rates.get(p["batter"]))
        if odds:
            odds["model"] = model
        if odds and cell:
            mix = hit_mix(cell)
            out_wp = _what_if(b, g, p, hit=None)
            hit_wp = {o: _what_if(b, g, p, hit=n) for o, n in HITS.items()}
            expected = (1 - cell["h_rate"]) * out_wp["home_wp"] + sum(mix[o] * hit_wp[o]["home_wp"] for o in HITS)
            odds["x_wpa_home"] = expected - p["before"]["home_wp"]
            if p["outcome"] in HITS:
                odds["alt"] = out_wp
            elif p["outcome"] in OUTS_IN_PLAY and cell["h_rate"] > 0:
                odds["alt"] = hit_wp[max(HITS, key=lambda o: mix[o])]  # the cell's most likely hit
        if odds:
            odds["stakes"], odds["score"] = score(p, odds)
        p["odds"] = odds
