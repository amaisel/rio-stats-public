"""Across-game views of your games: the records book, achievements, streaks and
sessions (nights of play). One chronological pass over game detail feeds them all,
so a record's history says exactly which game broke it and what it replaced.

Only games you played count, and only your side's feats and records.
"""

import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from .baselines import BaselineSet
from .queries import _round, game_detail, list_games
from .stats import shrink
from .story import ACHIEVEMENTS, RECORDS, game_feats, record_entries

TOP_N = 5
CALLOUT_KINDS = ("lucky", "robbed", "long_shot", "fooled")  # odds.py's `kind`s
SESSION_ROLLOVER_HOURS = 6  # a game at 1 AM belongs to the night before
STREAK_ODDS = 0.10  # a hit (or hitless) streak at most this likely, at his own rate, makes a character Hot (or Cold)
STREAK_PRIOR_GAMES = 10  # games' worth of the team's hit rate that each character's own is pulled toward


def night_of(iso: str | None) -> str | None:
    """The night a game was played: its local date, with days starting at 6 AM."""
    if not iso:
        return None
    return (datetime.fromisoformat(iso) - timedelta(hours=SESSION_ROLLOVER_HOURS)).date().isoformat()


def _night_label(night: str) -> str:
    d = datetime.fromisoformat(night)
    return f"{d:%a} {d:%b} {d.day}"


def _short(iso: str | None) -> str:
    d = datetime.fromisoformat(iso) if iso else None
    return f"{d:%b} {d.day}" if d else "—"


def _ref(g: dict) -> dict:
    return {"game_id": g["game_id"], "date": g["date"], "opponent": g["opponent"], "result": g["result"],
            "score": f"{g['my_score']}–{g['opp_score']}"}


def _better(key: str, a, b) -> bool:
    """True if record value a beats b."""
    return a < b if RECORDS[key][3] == "low" else a > b


def _counts(key: str, value) -> bool:
    """Zero hits, homers or runs is no record; neither is a play that cost you."""
    return RECORDS[key][3] == "low" or value > 0


class _Pass:
    """Everything one walk through your games produces."""

    def __init__(self, conn: sqlite3.Connection, bs: BaselineSet | None):
        # Oldest first: list_games is newest first, games that started together by game id.
        self.games = [g for g in reversed(list_games(conn)) if g["my_side"]]
        self.details: dict[int, dict] = {}
        self.entries: dict[str, list[dict]] = defaultdict(list)
        self.history: dict[str, list[dict]] = defaultdict(list)
        self.best: dict[str, dict] = {}
        self.feats: dict[str, list[dict]] = defaultdict(list)
        self.feats_by_game: dict[int, list[dict]] = defaultdict(list)
        self.hit_streak: dict[str, dict] = {}
        self._extended: dict[str, int] = {}  # char -> the game that last extended his current hit streak
        self.result_streak = {"current": None, "best_win": None, "best_loss": None}
        run: list[dict] = []
        for g in self.games:
            d = game_detail(conn, g["game_id"], bs)
            self.details[g["game_id"]] = d
            side, ref = g["my_side"], _ref(g)
            for e in record_entries(d):
                if e["team"] == side and _counts(e["key"], e["value"]):
                    self._mark(e["key"], {**ref, "char": e["char"], "value": e["value"], "event_num": e["event_num"],
                                          "detail": e["detail"]})
            for f in game_feats(d):
                if f["team"] == side:
                    inst = {**ref, "char": f["char"], "detail": f["detail"], "event_num": f["event_num"],
                            "first": not self.feats[f["key"]]}
                    self.feats[f["key"]].append(inst)
                    self.feats_by_game[g["game_id"]].append({"key": f["key"], **inst})
            for e in d["box"][side]:
                b = e["batting"]
                if not b["PA"]:
                    continue
                s = self.hit_streak.setdefault(e["char"], {"char": e["char"], "current": 0, "hitless": 0, "best": 0,
                                                           "best_end": None, "games": 0, "ab_games": 0,
                                                           "hit_games": 0, "start": None})
                s["games"] += 1
                if not b["AB"]:
                    continue  # a walks-only game neither extends a streak nor breaks one
                s["ab_games"] += 1
                s["hit_games"] += bool(b["H"])
                s["current"] = s["current"] + 1 if b["H"] else 0
                s["hitless"] = 0 if b["H"] else s["hitless"] + 1
                if s["current"]:
                    self._extended[e["char"]] = g["game_id"]
                else:
                    self._extended.pop(e["char"], None)
                if s["current"] == 1:
                    s["start"] = g["date"]
                if s["current"] > s["best"]:  # a tie never replaces the first streak to get there
                    s["best"], s["best_end"] = s["current"], ref
                if s["current"]:
                    self._mark("hit_streak", {**ref, "char": e["char"], "value": s["current"], "event_num": None,
                                              "detail": "games in a row with a hit", "start": s["start"]}, ranked=False)
            run = run + [g] if run and run[-1]["result"] == g["result"] else [g]
            self.result_streak["current"] = {"result": g["result"], "games": len(run), "since": _ref(run[0])}
            key = {"W": "best_win", "L": "best_loss"}.get(g["result"])
            if key and len(run) > (self.result_streak[key] or {}).get("games", 0):
                self.result_streak[key] = {"games": len(run), "start": _ref(run[0]), "end": ref}
            if g["result"] == "W":
                self._mark("win_streak", {**ref, "char": None, "value": len(run), "event_num": None,
                                          "detail": f"since {_short(run[0]['date'])}", "start": run[0]["date"]},
                           ranked=False)
        self._rate_streaks()

    def _rate_streaks(self) -> None:
        """Judge each current streak against the character's own per-game hit rate (games
        with a hit / games with an at-bat), pulled toward the team's. `hot_odds` is the
        chance of that many straight games with a hit at his rate, `cold_odds` of that
        many without one; either at most STREAK_ODDS flags him `hot` or `cold`."""
        total = sum(s["ab_games"] for s in self.hit_streak.values())
        team = sum(s["hit_games"] for s in self.hit_streak.values()) / total if total else None
        for s in self.hit_streak.values():
            own = s["hit_games"] / s["ab_games"] if s["ab_games"] else None
            rate = shrink(own, s["ab_games"], team, STREAK_PRIOR_GAMES)
            s["rate"] = rate
            s["hot_odds"] = rate ** s["current"] if rate is not None and s["current"] else None
            s["cold_odds"] = (1 - rate) ** s["hitless"] if rate is not None and s["hitless"] else None
            s["hot"] = s["hot_odds"] is not None and s["hot_odds"] <= STREAK_ODDS
            s["cold"] = s["cold_odds"] is not None and s["cold_odds"] <= STREAK_ODDS

    def _mark(self, key: str, item: dict, ranked: bool = True) -> None:
        """Rank a value for a record; when it beats the record, it becomes the record."""
        if ranked:
            self.entries[key].append(item)
        cur = self.best.get(key)
        if cur is None or _better(key, item["value"], cur["value"]):
            self.history[key].append({**item, "prev": cur and {k: cur[k] for k in ("value", "char", "game_id", "date")}})
            self.best[key] = item

    def chases(self) -> list[dict]:
        """Active streaks at or near their record: what the next game could break."""
        out = []
        cur = self.result_streak["current"]
        rec = self.best.get("win_streak")
        if cur and cur["result"] == "W" and rec and cur["games"] >= max(2, rec["value"] - 1):
            out.append({"key": "win_streak", "char": None, "current": cur["games"], "record": rec["value"],
                        "own": rec["game_id"] == self.latest})
        rec = self.best.get("hit_streak")
        for s in sorted(self.hit_streak.values(), key=lambda s: -s["current"]):
            if rec and s["current"] >= max(3, rec["value"] - 2):
                out.append({"key": "hit_streak", "char": s["char"], "current": s["current"], "record": rec["value"],
                            # his current streak holds it, not an earlier one of his that this one ties
                            "own": rec["char"] == s["char"] and rec["game_id"] == self._extended.get(s["char"])})
        return out

    @property
    def latest(self) -> int | None:
        return self.games[-1]["game_id"] if self.games else None

    def records_set_in(self, game_ids: set[int]) -> list[dict]:
        """Records broken in these games: the best mark they reached against the record
        as it stood before they broke it. A record's first-ever value isn't a broken
        record, but a later game in the same night can break it."""
        out = []
        for key in RECORDS:
            broke = [h for h in self.history.get(key, []) if h["game_id"] in game_ids and h["prev"] is not None]
            if not broke:
                continue
            last, prev = broke[-1], broke[0]["prev"]
            out.append({"key": key, "name": RECORDS[key][0], "format": RECORDS[key][2], **last, "prev": prev,
                        "standing": all(self.best[key][k] == last[k] for k in ("game_id", "value", "char", "event_num")),
                        # A streak that already held the record and kept going: the record it
                        # broke was set during this same streak.
                        "extends": RECORDS[key][1] == "streak" and prev["char"] == last["char"]
                        and (prev["date"] or "") >= (last.get("start") or "~")})
        return out


_CACHE: dict = {}


def _pass(conn: sqlite3.Connection, bs: BaselineSet | None) -> _Pass:
    """The pass for this database as it stands. The dashboard polls trophies and
    sessions together, so one walk serves both until a game is ingested (or the
    baselines object is replaced)."""
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    state = (path, tuple(conn.execute("SELECT count(*), max(start_ts), sum(n_events) FROM games").fetchone()),
             tuple(conn.execute("SELECT count(*), max(ingested_at) FROM ingest_log").fetchone()))
    hit = _CACHE.get("pass")
    if hit and hit[0] == state and hit[1] is bs:
        return hit[2]
    p = _Pass(conn, bs)
    _CACHE["pass"] = (state, bs, p)
    return p


def with_stories(conn: sqlite3.Connection, bs: BaselineSet | None, games: list[dict]) -> list[dict]:
    """Game summaries with each game's headline and excitement, from the cached pass
    where it has them (your games) and from game detail otherwise."""
    p = _pass(conn, bs)
    out = []
    for g in games:
        d = p.details.get(g["game_id"]) or game_detail(conn, g["game_id"], bs)
        st = d["story"] if d else None
        out.append({**g, "headline": st and st["headline"], "excitement": st and st["excitement"]})
    return out


def _top(key: str, items: list[dict]) -> list[dict]:
    sign = 1 if RECORDS[key][3] == "low" else -1
    ranked = sorted(items, key=lambda i: (sign * i["value"], i["date"] or ""))
    return ranked[:TOP_N]


def _records(p: _Pass) -> list[dict]:
    out = []
    for key, (name, scope, fmt, better) in RECORDS.items():
        hist = p.history.get(key, [])
        out.append({
            "key": key, "name": name, "scope": scope, "format": fmt, "better": better,
            "holder": p.best.get(key),
            "top": _top(key, p.entries.get(key, [])),
            "history": hist,
            "set_in_latest": bool(hist and hist[-1]["game_id"] == p.latest and hist[-1]["prev"] is not None),
        })
    # A hitting-streak board: each character's best, not every game of one streak.
    hit = next(r for r in out if r["key"] == "hit_streak")
    hit["top"] = [{**s["best_end"], "char": s["char"], "value": s["best"], "event_num": None, "detail": None}
                  for s in sorted(p.hit_streak.values(), key=lambda s: (-s["best"], s["best_end"]["date"] if s["best_end"] else ""))
                  if s["best"]][:TOP_N]
    return out


def _achievements(p: _Pass) -> list[dict]:
    out = []
    for key, (name, desc, kind) in ACHIEVEMENTS.items():
        inst = p.feats.get(key, [])
        out.append({
            "key": key, "name": name, "description": desc, "kind": kind,
            "count": len(inst),
            "games": len({i["game_id"] for i in inst}),
            "first": inst[0] if inst else None,
            "last": inst[-1] if inst else None,
            "recent": inst[-5:][::-1],
            "new_in_latest": bool(inst and inst[-1]["game_id"] == p.latest),
            "first_in_latest": bool(inst and inst[0]["game_id"] == p.latest),
        })
    return out


def trophies(conn: sqlite3.Connection, bs: BaselineSet | None) -> dict:
    p = _pass(conn, bs)
    streaks = sorted(p.hit_streak.values(), key=lambda s: (-s["current"], -s["best"], s["char"]))
    return _round({
        "games": len(p.games),
        "latest_game_id": p.latest,
        "records": _records(p),
        "achievements": _achievements(p),
        "streaks": {"result": p.result_streak, "hitting": streaks},
        "chases": p.chases(),
    }, 4)


def _session_summary(p: _Pass, night: str, games: list[dict]) -> dict:
    ids = {g["game_id"] for g in games}
    wpa: dict[str, float] = defaultdict(float)
    box: dict[str, dict] = {}
    for g in games:
        d, side = p.details[g["game_id"]], g["my_side"]
        for kind in ("batters", "pitchers", "baserunners"):
            for r in d["wpa_leaders"].get(kind, []):
                if r["team"] == side:
                    wpa[r["char"]] += r["wpa"]
        for e in d["box"][side]:
            b = box.setdefault(e["char"], {"char": e["char"], "G": 0, "PA": 0, "AB": 0, "H": 0, "HR": 0, "RBI": 0,
                                           "K": 0, "outs": 0, "ER": 0, "pK": 0})
            b["G"] += 1
            for k in ("PA", "AB", "H", "HR", "K"):
                b[k] += e["batting"][k]
            b["RBI"] += e["rbi"] or 0
            if e.get("pitching"):
                b["outs"] += e["pitching"]["outs"]
                b["ER"] += e["pitching"]["ER"]
                b["pK"] += e["pitching"]["K"]
    performers = sorted(({**b, "wpa": wpa.get(c, 0.0)} for c, b in box.items()), key=lambda b: -b["wpa"])
    results = [g["result"] for g in games]
    return {
        "night": night,
        "label": _night_label(night),
        "W": results.count("W"), "L": results.count("L"), "T": results.count("T"),
        "runs_for": sum(g["my_score"] for g in games),
        "runs_against": sum(g["opp_score"] for g in games),
        "games": [{**g, "headline": p.details[g["game_id"]]["story"]["headline"],
                   "excitement": p.details[g["game_id"]]["story"]["excitement"],
                   "feats": p.feats_by_game.get(g["game_id"], [])} for g in games],
        "mvp": performers[0] if performers else None,
        "performers": performers[:5],
        "feats": [f for g in games for f in p.feats_by_game.get(g["game_id"], [])],
        "records": p.records_set_in(ids),
    }


def sessions(conn: sqlite3.Connection, bs: BaselineSet | None, *, last: int | None = None) -> list[dict]:
    """Nights of play, newest first."""
    p = _pass(conn, bs)
    by_night: dict[str, list[dict]] = defaultdict(list)
    for g in p.games:
        by_night[night_of(g["date"])].append(g)
    nights = sorted(by_night, reverse=True)[:last]
    return _round([_session_summary(p, n, by_night[n]) for n in nights], 4)


def callouts(conn: sqlite3.Connection, bs: BaselineSet | None, *, last: int | None = None) -> dict:
    """How often the odds called a play out (`odds.kind`) in your games: every callout in
    each game's plays, not just the few `surprises` the story keeps. `kinds` leads with
    `all`, then each kind, split by whose bat it was (`mine`, `opp`); rates are per game.
    `baselines` says which pools (and how many community games) the odds came from."""
    p = _pass(conn, bs)
    games = p.games[-last:] if last else p.games
    n: Counter = Counter()
    for g in games:
        for play in p.details[g["game_id"]]["plays"]:
            kind = (play["odds"] or {}).get("kind")
            if kind:
                side = "mine" if play["batting_team"] == g["my_side"] else "opp"
                n["all", side] += 1
                n[kind, side] += 1

    def row(kind: str) -> dict:
        mine, opp = n[kind, "mine"], n[kind, "opp"]
        rate = lambda x: x / len(games) if games else None  # noqa: E731
        return {"kind": kind, "callouts": mine + opp, "per_game": rate(mine + opp),
                "mine": mine, "mine_per_game": rate(mine), "opp": opp, "opp_per_game": rate(opp)}

    pools = {(b["label"], b["games"]) for b in (p.details[g["game_id"]]["baseline"] for g in games)}
    return _round({"games": len(games), "baselines": [{"label": lb, "games": k} for lb, k in sorted(pools)],
                   "kinds": [row(k) for k in ("all", *CALLOUT_KINDS)]}, 3)


def game_context(conn: sqlite3.Connection, bs: BaselineSet | None, game_id: int) -> dict | None:
    """Where one game sits in your history: its night, records it broke, feats it unlocked."""
    p = _pass(conn, bs)
    g = next((g for g in p.games if g["game_id"] == game_id), None)
    if g is None:
        return None
    night = night_of(g["date"])
    tonight = [x for x in p.games if night_of(x["date"]) == night]
    return _round({
        "game_id": game_id,
        "night": night,
        "night_label": _night_label(night),
        "game_number": next(i for i, x in enumerate(tonight, 1) if x["game_id"] == game_id),
        "night_games": len(tonight),
        "night_record": {r: sum(x["result"] == r for x in tonight[: [x["game_id"] for x in tonight].index(game_id) + 1])
                         for r in ("W", "L", "T")},
        "career_game_number": next(i for i, x in enumerate(p.games, 1) if x["game_id"] == game_id),
        "career_games": len(p.games),
        "excitement_rank": 1 + sum(x["story"]["excitement"]["adjusted"] > p.details[game_id]["story"]["excitement"]["adjusted"]
                                   for x in p.details.values()),
        "records": p.records_set_in({game_id}),
        "feats": [{**f, "name": ACHIEVEMENTS[f["key"]][0], "kind": ACHIEVEMENTS[f["key"]][2]}
                  for f in p.feats_by_game.get(game_id, [])],
    }, 4)
