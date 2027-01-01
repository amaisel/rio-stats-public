"""Pitching breakdown for one pitcher: the arsenal (mix, per-pitch results) and
sequencing (what follows each pitch, and the mix by count and situation). Pure: it
takes pitch rows (queries.pitching builds them) and returns JSON-safe dicts.

A pitch row is one events row with a pitch (pickoff throws have none), plus `xba`:
on the pitch that ended a plate appearance, its expected hits (0 for a strikeout, a
trusted cell's hit rate for a ball in play), or None when it counts toward no xBA
at-bat (a bunt, a ball in play without a trusted cell, a sacrifice).
"""

from collections import Counter, defaultdict

HITS = ("1B", "2B", "3B", "HR")
NOT_AB = {"SH", "SF", "BB", "HBP"}
OUTCOME_KEYS = ("K", "OUT", "1B", "2B", "3B", "HR")
NO_SWING = {None, "None", "Bunt"}  # Rio writes a bunt as contact with no swing

BASE_LABELS = {"Curve": "Curve", "ChangeUp": "Changeup"}
LABEL_ORDER = ("Charge", "Slider", "Changeup", "Curve",
               "Star charge", "Star slider", "Star changeup", "Star curve")

ROW_MIN_PITCHES = 5  # a "What comes next" row needs this many pitches
SOLID_AB = 5  # a dot or a read rests on at least this many xBA at-bats
THIN_THROWN = 20  # the arsenal panel says "too few to read much into" under this
READ_GAP = 0.05  # the arsenal read names a pitch hit this much harder than the pitcher overall
SEQ_GAP = 0.10  # the sequencing read compares two follow-ups this far apart
FIRST_MIN = 10  # first pitches before the read says what a pitcher starts with


def pitch_label(pitch_type: str | None, charge_type: str | None, star_pitch) -> str | None:
    """One name per pitch. A charge is a Slider when Rio says so, else a Charge (Perfect,
    or a charge type it couldn't decode: in practice those are all star pitches). A star
    pitch is "Star " + its base name, since each character's star pitch differs."""
    if charge_type == "Charged Captain Star":
        return "Star charge"
    if not pitch_type:
        return None
    if pitch_type == "Charge":
        base = "Slider" if charge_type == "Slider" else "Charge"
    else:
        base = BASE_LABELS.get(pitch_type, pitch_type)
    return f"Star {base.lower()}" if star_pitch else base


def label_order(labels) -> list[str]:
    return sorted(labels, key=lambda t: (LABEL_ORDER.index(t) if t in LABEL_ORDER else len(LABEL_ORDER), t))


def is_swing(p: dict) -> bool:
    return p.get("swing") not in NO_SWING


def _div(a, b):
    return a / b if b else None


def summarize(pitches: list[dict]) -> dict:
    """Per-pitch and per-ending stats for a set of pitch rows."""
    n = len(pitches)
    swings = [p for p in pitches if is_swing(p)]
    whiffs = sum(not p["contact"] for p in swings)
    ended = [p for p in pitches if p["pa_end"]]
    out = Counter()
    for p in ended:
        o = p["pa_outcome"]
        out[o if o in HITS or o == "K" else "OUT"] += 1
    ab = sum(p["pa_outcome"] not in NOT_AB for p in ended)
    h = sum(p["pa_outcome"] in HITS for p in ended)
    xs = [p["xba"] for p in ended if p.get("xba") is not None]
    speeds = [p["pitch_speed"] for p in pitches if p.get("pitch_speed") is not None]
    pa = len(ended)
    return {
        "thrown": n,
        "speed": _div(sum(speeds), len(speeds)),
        "swings": len(swings),
        "whiffs": whiffs,
        "swing_pct": _div(len(swings), n),
        "whiff_pct": _div(whiffs, len(swings)),
        "pa": pa, "ab": ab, "h": h, "k": out["K"], "hr": out["HR"],
        "k_pct": _div(out["K"], pa),
        "avg": _div(h, ab),
        "xba": _div(sum(xs), len(xs)),
        "xba_ab": len(xs),
        "outcomes": {k: out[k] for k in OUTCOME_KEYS},
    }


def mark_sequence(pitches: list[dict]) -> None:
    """Set each pitch row's `prev`: the label of the pitch before it to the same batter
    in the same plate appearance by the same pitcher, or None (a first pitch). Rows must
    be in game order with every pitcher's pitches; pickoff throws are already out."""
    last: dict = {}
    for p in pitches:
        key = (p["game_id"], p["inning"], p["half"], p["batter_roster_loc"])
        prev = last.get(p["game_id"])
        p["prev"] = prev["label"] if prev and prev["key"] == key and prev["pitcher"] == p["pitcher_char"] else None
        last[p["game_id"]] = None if p["pa_end"] else {"key": key, "pitcher": p["pitcher_char"], "label": p["label"]}


def _runners(bases: int | None) -> str:
    bases = bases or 0
    if bases == 0:
        return "Bases empty"
    if bases == 1:
        return "Runner on 1st"
    return "Runners in scoring position" if bases & 6 else "Runner on 1st"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


CONTEXTS = (
    ("Count", lambda p: _plural(p["strikes"], "strike", "strikes"), ["0 strikes", "1 strike", "2 strikes"]),
    ("Runners", lambda p: _runners(p["base_state_before"]),
     ["Bases empty", "Runner on 1st", "Runners in scoring position"]),
    ("Outs", lambda p: _plural(p["outs"], "out", "outs"), ["0 outs", "1 out", "2 outs"]),
    ("Star Chance", lambda p: "Star Chance" if p.get("star_chance") else "No Star Chance",
     ["No Star Chance", "Star Chance"]),
)


def _row(label: str, key: str, sel: list[dict], types: list[str]) -> dict:
    by = defaultdict(list)
    for p in sel:
        by[p["label"]].append(p)
    dots = []
    for t in types:
        if not by.get(t):
            continue
        s = summarize(by[t])
        dots.append({"pitch": t, "thrown": s["thrown"], "usage": s["thrown"] / len(sel),
                     "xba": s["xba"], "xba_ab": s["xba_ab"], "swings": s["swings"], "whiffs": s["whiffs"],
                     "whiff_pct": s["whiff_pct"]})
    return {"label": label, "key": key, "n": len(sel), "dots": dots}


def _a(label: str) -> str:
    return f"an {label.lower()}" if label[0].lower() in "aeiou" else f"a {label.lower()}"


def _f3(v: float) -> str:
    return f"{v:.3f}".lstrip("0") if v < 1 else f"{v:.3f}"


def _pct(v: float) -> str:
    return f"{round(v * 100)}%"


def arsenal_read(name: str, types: list[dict], overall: dict) -> str | None:
    if not types:
        return None
    top = types[0]
    bits = [f"{name} leans on the {top['pitch'].lower()}: {_pct(top['usage'])} of pitches"]
    if top["whiff_pct"] is not None and top["swings"] >= SOLID_AB:
        bits[0] += f", {_pct(top['whiff_pct'])} whiffs"
    bits[0] += "."
    if overall["xba"] is not None:
        solid = [t for t in types if t["xba"] is not None and t["xba_ab"] >= SOLID_AB]
        if solid:
            worst = max(solid, key=lambda t: t["xba"])
            if worst["xba"] >= overall["xba"] + READ_GAP:
                bits.append(f"The {worst['pitch'].lower()} gets hit hardest: {_f3(worst['xba'])} xBA against "
                            f"over {worst['xba_ab']} at-bats, vs {_f3(overall['xba'])} overall.")
    return " ".join(bits)


def sequencing_read(name: str, rows: list[dict]) -> str | None:
    bits = []
    first = next((r for r in rows if r["key"] == "first"), None)
    if first and first["n"] >= FIRST_MIN and first["dots"]:
        top = max(first["dots"], key=lambda d: d["thrown"])
        bits.append(f"{name} starts batters with the {top['pitch'].lower()} {_pct(top['usage'])} of the time.")
    best = None
    for r in rows:
        if not r["key"].startswith("after:"):
            continue
        solid = [d for d in r["dots"] if d["xba"] is not None and d["xba_ab"] >= SOLID_AB]
        if len(solid) < 2:
            continue
        lo, hi = min(solid, key=lambda d: d["xba"]), max(solid, key=lambda d: d["xba"])
        gap = hi["xba"] - lo["xba"]
        if gap >= SEQ_GAP and (best is None or gap > best[0]):
            best = (gap, r, lo, hi)
    if best:
        _, r, lo, hi = best
        after = r["key"].split(":", 1)[1]

        def what(d):
            return f"another {after.lower()}" if d["pitch"] == after else f"the {d['pitch'].lower()}"

        s = (f"After {_a(after)}, {what(lo)} has allowed {_f3(lo['xba'])} and {what(hi)} {_f3(hi['xba'])}")
        if hi["usage"] >= lo["usage"] or hi["usage"] >= 0.25:
            s += f", yet {_a(hi['pitch'])} follows {_a(after)} {_pct(hi['usage'])} of the time"
        bits.append(s + ".")
    return " ".join(bits) or None


def breakdown(name: str, pitches: list[dict]) -> dict:
    """Arsenal and sequencing for one pitcher's pitch rows (each with `label`, `prev`)."""
    overall = summarize(pitches)
    by = defaultdict(list)
    for p in pitches:
        by[p["label"]].append(p)
    types = []
    for t in label_order(by):
        s = summarize(by[t])
        types.append({"pitch": t, "usage": s["thrown"] / len(pitches), **s})
    types.sort(key=lambda t: -t["thrown"])
    names = label_order(by)
    games = {p["game_id"] for p in pitches}

    rows = []
    first = [p for p in pitches if p["prev"] is None]
    groups = [{"title": "What comes next", "rows": rows}]
    if first:
        rows.append(_row("First pitch", "first", first, names))
    for t in names:
        sel = [p for p in pitches if p["prev"] == t]
        if len(sel) >= ROW_MIN_PITCHES:
            rows.append(_row(f"After {t.lower()}", f"after:{t}", sel, names))
    for title, key, order in CONTEXTS:
        sub = defaultdict(list)
        for p in pitches:
            sub[key(p)].append(p)
        groups.append({"title": title, "rows": [_row(lab, f"{title}:{lab}", sub[lab], names)
                                                 for lab in order if sub.get(lab)]})
    return {
        "pitcher": name,
        "pitches": len(pitches),
        "batters": overall["pa"],
        "games": len(games),
        "has_xba": overall["xba"] is not None,
        "arsenal": {"read": arsenal_read(name, types, overall), "types": types, "all": overall,
                    "thin_thrown": THIN_THROWN},
        "sequencing": {"read": sequencing_read(name, rows), "overall_xba": overall["xba"], "groups": groups,
                       "solid_ab": SOLID_AB},
    }
