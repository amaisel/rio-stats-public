"""Each park's fence, estimated from where balls came down, and what it says about a
homer: how far it would have carried, in how many parks it's gone, and whether it was a
no-doubter or a wall-scraper. Pure functions; the table lives in baselines.json
(`fences`, built by `rio baselines` from every game in the all-games pool).

Rio logs a homer where it first hits something past the wall (stands, structures), so
each spray slice's nearest over-the-fence homer is an upper bound (`hi`); homers logged
at ground level are inside-the-park ones. The fence itself (`est`) is the deepest
in-park contact: a fair ball's first bounce on the ground, or a hit logged off the
ground deep in the outfield, which came off the wall face (#18 has the measurements).
`lo` is the deepest ground landing alone.
"""

import math
from collections import defaultdict

SLICE_DEG = 2.0  # 5° slices overlap where the wall curves (#18)
FOUL_DEG = 45.0  # the foul lines, either side of center field
GROUND_Y = 0.5  # metres: a landing below this is on the ground
WALL_MIN_DIST = 45.0  # metres: a hit logged off the ground beyond this came off the wall
FENCE_MIN_HR = 3  # over-the-fence homers a slice needs...
FENCE_MIN_IN = 10  # ...and in-park balls
FENCE_MAX_GAP = 3.0  # metres from the deepest in-park ball to the nearest homer; past this nothing reached the wall, so the slice borrows
NO_DOUBTER_M = 10.0  # a homer that carries this far past its own park's fence
WALL_SCRAPER_M = 3.0  # one that carries no farther than this past it
DRAG = 0.996  # every velocity component, every frame (the game's air resistance)
HITS = ("1B", "2B", "3B")


def spray_deg(x: float, z: float) -> float:
    """Degrees off the center-field line, negative toward left field."""
    return math.degrees(math.atan2(x, z))


def _slice(deg: float) -> int:
    return math.floor((max(-FOUL_DEG, min(FOUL_DEG - 1e-9, deg)) + FOUL_DEG) / SLICE_DEG)


def carry(c: dict) -> float | None:
    """How far a ball would have carried before landing, in metres: its horizontal speed
    (metres a frame) slowed by DRAG every frame for its hang time (Rio's predicted frames
    to the ground). Matches logged ground landings to ~1% (#18). For a homer, which Rio
    logs where it hits the stands, this is the ground-level distance."""
    vx, vz, n = c.get("velocity_x"), c.get("velocity_z"), c.get("hang_time")
    if vx is None or vz is None or not n:
        return None
    return math.hypot(vx, vz) * DRAG * (1 - DRAG ** n) / (1 - DRAG)


def estimate(rows: list[dict]) -> dict[str, list[dict]]:
    """{stadium: [{deg, lo, hi, est, n_hr, n_in, borrowed}]} in SLICE_DEG slices from the
    left-field line (`deg` is the slice's left edge). Rows are fair balls with stadium,
    landing_x/y/z and pa_outcome. A slice needs FENCE_MIN_HR homers and FENCE_MIN_IN
    in-park balls, with its deepest in-park ball within FENCE_MAX_GAP of its nearest
    homer; others borrow `est` from the nearest good slices either side (interpolated),
    and a park with fewer than half its slices good gets no table."""
    n = round(2 * FOUL_DEG / SLICE_DEG)
    acc: dict[str, list[dict]] = defaultdict(lambda: [{"hr": [], "ground": [], "wall": []} for _ in range(n)])
    for r in rows:
        x, y, z, park = r.get("landing_x"), r.get("landing_y"), r.get("landing_z"), r.get("stadium")
        if x is None or z is None or y is None or not park:
            continue
        deg, d = spray_deg(x, z), math.hypot(x, z)
        if abs(deg) > FOUL_DEG:
            continue
        s = acc[park][_slice(deg)]
        if y < GROUND_Y:
            s["ground"].append(d)  # inside-the-park homers included
        elif r["pa_outcome"] == "HR":
            s["hr"].append(d)
        elif r["pa_outcome"] in HITS and d > WALL_MIN_DIST:
            s["wall"].append(d)
    out = {}
    for park, slices in acc.items():
        table = []
        for i, s in enumerate(slices):
            inside = s["ground"] + s["wall"]
            hi = min(s["hr"]) if s["hr"] else None
            est = max(inside) if inside else None
            if est is not None and hi is not None:
                est = min(est, hi)
            good = (len(s["hr"]) >= FENCE_MIN_HR and len(inside) >= FENCE_MIN_IN and est is not None
                    and hi - est <= FENCE_MAX_GAP)
            table.append({"deg": -FOUL_DEG + i * SLICE_DEG, "lo": max(s["ground"]) if s["ground"] else None,
                          "hi": hi, "est": est if good else None, "n_hr": len(s["hr"]), "n_in": len(inside),
                          "borrowed": False})
        good = [i for i, t in enumerate(table) if t["est"] is not None]
        if len(good) * 2 < len(table):
            continue
        for i, t in enumerate(table):
            if t["est"] is not None:
                continue
            left = max((j for j in good if j < i), default=None)
            right = min((j for j in good if j > i), default=None)
            if left is None or right is None:
                t["est"] = table[right if left is None else left]["est"]
            else:
                f = (i - left) / (right - left)
                t["est"] = table[left]["est"] * (1 - f) + table[right]["est"] * f
            t["borrowed"] = True
        out[park] = [{k: round(v, 1) if isinstance(v, float) else v for k, v in t.items()} for t in table]
    return out


def fence_at(table: list[dict], deg: float) -> float | None:
    """A park's fence (metres) at a spray angle; the slice width is the table's own."""
    if not table:
        return None
    width = table[1]["deg"] - table[0]["deg"] if len(table) > 1 else 2 * FOUL_DEG
    i = math.floor((max(-FOUL_DEG, min(FOUL_DEG - 1e-9, deg)) - table[0]["deg"]) / width)
    return table[max(0, min(len(table) - 1, i))]["est"]


def homer(c: dict | None, park: str | None, fences: dict[str, list[dict]]) -> dict | None:
    """What a homer's flight says, given the fence tables: its ground-level `distance`
    (its `carry`, but never short of the logged `impact`, since it had to get that far),
    `gone_in` how many of the `parks` it clears at its spray angle (always its own), its
    own park's `fence`, `margin` past it, and a `label`: No-doubter (NO_DOUBTER_M or more
    past it) or Wall-scraper (WALL_SCRAPER_M or less). A homer logged on the ground is
    Inside-the-park: no margin, gone in none. None without a landing spot or tables."""
    if not c or not fences or c.get("landing_x") is None or c.get("landing_z") is None:
        return None
    deg = spray_deg(c["landing_x"], c["landing_z"])
    impact = math.hypot(c["landing_x"], c["landing_z"])
    walls = {p: fence_at(t, deg) for p, t in fences.items()}
    own = walls.get(park)
    parks = sum(w is not None for w in walls.values())
    if c.get("landing_y") is not None and c["landing_y"] < GROUND_Y:
        return {"distance": impact, "impact": impact, "spray": deg, "fence": own, "margin": None,
                "label": "Inside-the-park", "gone_in": 0, "parks": parks}
    dist = max(carry(c) or 0.0, impact)
    margin = dist - own if own is not None else None
    label = None if margin is None else "No-doubter" if margin >= NO_DOUBTER_M else \
        "Wall-scraper" if margin <= WALL_SCRAPER_M else None
    return {"distance": dist, "impact": impact, "spray": deg, "fence": own, "margin": margin, "label": label,
            "gone_in": sum(dist > w or p == park for p, w in walls.items() if w is not None), "parks": parks}
