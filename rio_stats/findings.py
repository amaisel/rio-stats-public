"""What a stat page found, as cards: a number (`stat`), what it's the number of (`caption`)
and one sentence behind it (`text`), the shape `queries.lab_notes` uses on the hitting lab.

Pure: each function takes a page's payload and returns the cards in order of interest,
each with a `key` so a page can skip what its own tiles already say (the Team page shows
one card from each of batting, pitching and fielding). A card needs the same samples the
dashboard uses to show a row (`web/src/sample.ts`), so a 2-PA hitter is never the best bat.
"""

from __future__ import annotations

MIN_PA = 20
MIN_OUTS = 27
MIN_FIELD_BALLS = 20
INFIELD = ("P", "C", "1B", "2B", "3B", "SS")
OUTFIELD = ("LF", "CF", "RF")
#: A worst hitter or pitcher is called out only this far from average (wRC+ / ERA- points).
WEAK_GAP = 20
#: The whiff leader gets a card only this far above the staff (share of swings).
WHIFF_GAP = 0.04


def _whose(side: str | None) -> str:
    return {"mine": "your", "opp": "the CPU's"}.get(side or "", "the")


def _rate(v: float | None) -> str:
    return "—" if v is None else f"{v:.3f}"[1:] if 0 <= v < 1 else f"{v:.3f}"


def _pct(v: float) -> str:
    return f"{round(100 * v)}%"


def _ip(outs: int) -> str:
    return f"{outs // 3}.{outs % 3}"


def _signed(v: float, digits: int = 1) -> str:
    s = f"{abs(v):.{digits}f}"
    return f"+{s}" if v > 0 else f"−{s}" if v < 0 else s


def _whole(v: float) -> str:
    r = round(v)
    return f"−{-r}" if r < 0 else f"{r}"


def _better(minus: float) -> str:
    d = round(100 - minus)
    return f"{abs(d)}% {'better' if d > 0 else 'worse'} than average" if d else "right at average"


def batting_notes(chars: list[dict], side: str | None = "mine") -> list[dict]:
    """Best bat (regressed wRC+), who hits the homers, and the weakest regular."""
    whose = _whose(side)
    regs = [c for c in chars if c["batting"]["PA"] >= MIN_PA and c["regressed"].get("wRC_plus") is not None]
    notes: list[dict] = []
    if regs:
        top = max(regs, key=lambda c: c["regressed"]["wRC_plus"])
        b = top["batting"]
        notes.append({"key": "best_bat", "stat": _whole(b['wRC_plus'] if b.get('wRC_plus') is not None else top['regressed']['wRC_plus']),
                      "caption": f"wRC+ for {top['char']}, {whose} best bat",
                      "text": f"{_rate(b['AVG'])} AVG and {_rate(b['SLG'])} SLG over {b['PA']} PA. "
                              f"100 is an average hitter in your games."})
    homers = sum(c["batting"]["HR"] for c in chars)
    if homers >= 5:
        slug = max(chars, key=lambda c: (c["batting"]["HR"], -c["batting"]["PA"]))
        b = slug["batting"]
        if b["HR"] >= 3:
            notes.append({"key": "homers", "stat": f"{b['HR']}",
                          "caption": f"of {whose} {homers} homers came from {slug['char']}",
                          "text": f"{_pct(b['HR'] / homers)} of the lineup's home runs, one every "
                                  f"{b['PA'] / b['HR']:.1f} plate appearances."})
    if len(regs) >= 3:
        low = min(regs, key=lambda c: c["regressed"]["wRC_plus"])
        if low["regressed"]["wRC_plus"] <= 100 - WEAK_GAP:
            b = low["batting"]
            raw = b.get("wRC_plus")
            notes.append({"key": "weak_bat", "stat": _whole(raw if raw is not None else low['regressed']['wRC_plus']),
                          "caption": f"wRC+ for {low['char']}, the weakest regular",
                          "text": f"{_rate(b['AVG'])} AVG and {_rate(b['SLG'])} SLG over {b['PA']} PA."})
    return notes


def pitching_notes(stats: dict, side: str | None = "mine") -> list[dict]:
    """The staff against the league, the best and the most-hit arm, and the whiff leader."""
    whose = _whose(side)
    team = stats["team"]
    notes: list[dict] = []
    tm = team["pitching"].get("ERA_minus")
    if tm is not None:
        notes.append({"key": "staff", "stat": f"{round(tm)}", "caption": f"ERA- for {whose} staff, {_better(tm)}",
                      "text": f"{team['pitching']['ERA']:.2f} ERA against {team['lg']['ERA']:.2f} for the league "
                              f"in your games. 100 is average, lower is better."})
    regs = [p for p in stats["pitchers"] if p["pitching"]["outs"] >= MIN_OUTS and p["pitching"].get("ERA_minus") is not None]
    if not regs:
        return notes
    best = min(regs, key=lambda p: p["pitching"]["ERA_minus"])
    bp = best["pitching"]
    if bp["ERA_minus"] < 100:
        fip = bp.get("FIP_minus")
        why = ("" if fip is None else
               f" FIP- {round(fip)} agrees: the strikeouts and homers back it up." if fip <= bp["ERA_minus"] + WEAK_GAP else
               f" FIP- {round(fip)} says the defense helped.")
        notes.append({"key": "best_arm", "stat": f"{round(bp['ERA_minus'])}",
                      "caption": f"ERA- for {best['char']}, {whose} best arm",
                      "text": f"{bp['ERA']:.2f} ERA over {_ip(bp['outs'])} innings, {_better(bp['ERA_minus'])}.{why}"})
    worst = max(regs, key=lambda p: p["pitching"]["ERA_minus"])
    wp = worst["pitching"]
    if worst is not best and wp["ERA_minus"] >= 100 + WEAK_GAP // 2:
        avg = worst["against"].get("AVG")
        notes.append({"key": "weak_arm", "stat": f"{round(wp['ERA_minus'])}",
                      "caption": f"ERA- for {worst['char']}, the arm that gets hit",
                      "text": f"{wp['ERA']:.2f} ERA over {_ip(wp['outs'])} innings"
                              + (f"; batters hit {_rate(avg)} against {worst['char']}." if avg is not None else ".")})
    staff_whiff = team["pitches"].get("whiff_pct")
    whiffs = [p for p in regs if p["pitches"].get("whiff_pct") is not None]
    if whiffs and staff_whiff is not None:
        top = max(whiffs, key=lambda p: p["pitches"]["whiff_pct"])
        if top["pitches"]["whiff_pct"] >= staff_whiff + WHIFF_GAP:
            notes.append({"key": "whiff", "stat": _pct(top["pitches"]["whiff_pct"]),
                          "caption": f"of swings miss against {top['char']}",
                          "text": f"The staff as a whole gets {_pct(staff_whiff)}. "
                                  f"{top['pitching']['K']} strikeouts in {_ip(top['pitching']['outs'])} innings."})
    return notes


def fielding_notes(rows: list[dict], side: str | None = "mine") -> list[dict]:
    """Runs saved in all, infield against outfield, the best glove and the weak spot, and
    the arm and double plays once `rio baselines` has their tables."""
    whose = _whose(side)
    if not rows:
        return []
    notes: list[dict] = []
    total = sum(r["runs"] for r in rows)
    balls = sum(r["balls"] for r in rows)
    hits = sum(r["hits_saved"] or 0 for r in rows)
    notes.append({"key": "total", "stat": _signed(total), "caption": f"runs saved by {whose} fielders",
                  "text": f"{_signed(hits)} hits saved on {balls} balls in play, against an average fielder on the same balls."})
    groups = {name: [r for r in rows if r["pos"] in poss] for name, poss in (("infield", INFIELD), ("outfield", OUTFIELD))}
    gb = {k: sum(r["balls"] for r in v) for k, v in groups.items()}
    if all(n >= MIN_FIELD_BALLS for n in gb.values()):
        gr = {k: sum(r["runs"] for r in v) for k, v in groups.items()}
        hi, lo = sorted(gr, key=gr.get, reverse=True)
        notes.append({"key": "groups", "stat": _signed(gr[hi]), "caption": f"runs from the {hi}; the {lo}: {_signed(gr[lo])}",
                      "text": f"The {hi} played {gb[hi]} balls, the {lo} {gb[lo]}."})
    # Ranked like the Fielding page's Best glove tile: the best-guess rate per 100 batters.
    regs = [r for r in rows if r["balls"] >= MIN_FIELD_BALLS and (r.get("regressed") or {}).get("per100") is not None]
    if regs:
        best = max(regs, key=lambda r: r["regressed"]["per100"])
        if best["runs"] > 0:
            notes.append({"key": "best_glove", "stat": _signed(best["runs"]),
                          "caption": f"runs for {best['char']} at {best['pos']}, {whose} best glove",
                          "text": f"{_signed(best['hits_saved'] or 0)} hits saved on {best['balls']} balls."})
        worst = min(regs, key=lambda r: r["regressed"]["per100"])
        if worst["runs"] < -1 and worst is not best:
            notes.append({"key": "weak_glove", "stat": _signed(worst["runs"]),
                          "caption": f"runs for {worst['char']} at {worst['pos']}, the weak spot",
                          "text": f"{_signed(worst['hits_saved'] or 0)} hits saved on {worst['balls']} balls."})
    arm_n = sum(r["arm_chances"] for r in rows)
    if arm_n >= MIN_FIELD_BALLS:
        arm = sum(r["arm_runs"] for r in rows)
        notes.append({"key": "arm", "stat": _signed(arm), "caption": "runs from outfield arms",
                      "text": f"{sum(r['kills'] for r in rows)} runners thrown out in {arm_n} chances, against how often the community's outfielders hold or throw out the same runners."})
    return notes
