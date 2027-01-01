"""career.py on made-up games: records, streaks and rankings."""

import pytest

from rio_stats import career

LINE = {"H": (4, 1), "-": (4, 0), "w": (0, 0, 1)}  # (at-bats, hits[, plate appearances])


def _line(char, ab, h, pa=None):
    """A batting line for one of your characters (plate appearances default to at-bats)."""
    return {"char": char, "batting": {"PA": ab if pa is None else pa, "AB": ab, "H": h}}


@pytest.fixture
def season(monkeypatch):
    """Walk made-up games, oldest first: each is {"result", "runs", "lines": [(char, ab, h[, pa])]}."""

    def walk(games):
        rows, details = [], {}
        for i, g in enumerate(games, 1):
            won = g.get("result", "W") == "W"
            rows.append({"game_id": i, "date": f"2026-10-{i:02d}T20:00", "my_side": "home", "opponent": "CPU",
                         "result": g.get("result", "W"), "my_score": 3 if won else 1, "opp_score": 1 if won else 3})
            entries = [{"key": "runs", "team": "home", "char": None, "value": g["runs"], "event_num": None,
                        "detail": None}] if "runs" in g else []
            details[i] = {"box": {"home": [_line(*line) for line in g.get("lines", [])]}, "entries": entries}
        monkeypatch.setattr(career, "list_games", lambda conn: rows[::-1])
        monkeypatch.setattr(career, "game_detail", lambda conn, gid, bs: details[gid])
        monkeypatch.setattr(career, "record_entries", lambda d: d["entries"])
        monkeypatch.setattr(career, "game_feats", lambda d: [])
        return career._Pass(None, None)

    return walk


def _batters(**patterns):
    """One game per letter for each character: H = a hit, - = hitless, w = a walk and no at-bat."""
    n = max(len(p) for p in patterns.values())
    return [{"lines": [(char, *LINE[p[i]]) for char, p in patterns.items()]} for i in range(n)]


def test_excitement_rank_uses_the_adjusted_value(monkeypatch):
    # Game 1 swung more in total, but over more innings; adjusted for length, game 2 is the wilder one.
    def game(gid, raw, adjusted):
        return {"story": {"excitement": {"value": raw, "adjusted": adjusted}}}

    p = career._Pass.__new__(career._Pass)
    p.details = {1: game(1, 3.4, 2.4), 2: game(2, 2.8, 2.8)}
    p.games = [{"game_id": g, "date": f"2026-10-0{g}T20:00", "result": "W"} for g in (1, 2)]
    p.history, p.best, p.feats_by_game = {}, {}, {}
    monkeypatch.setattr(career, "_pass", lambda conn, bs: p)
    assert career.game_context(None, None, 1)["excitement_rank"] == 2
    assert career.game_context(None, None, 2)["excitement_rank"] == 1


def test_a_walks_only_game_neither_extends_a_hit_streak_nor_breaks_it(season):
    s = season(_batters(Mario="HHwH")).hit_streak["Mario"]
    assert (s["current"], s["games"], s["ab_games"], s["hit_games"]) == (3, 4, 3, 3)
    s = season(_batters(Mario="-w-")).hit_streak["Mario"]  # nor does it end a hitless streak
    assert (s["current"], s["hitless"]) == (0, 2)


def test_streaks_are_judged_against_the_characters_own_rate(season, monkeypatch):
    monkeypatch.setattr(career, "STREAK_PRIOR_GAMES", 10)
    monkeypatch.setattr(career, "STREAK_ODDS", 0.10)
    # Mario hits in every game and Luigi in none: the team's rate is .5, each pulled halfway to it.
    p = season(_batters(Mario="H" * 10, Luigi="-" * 10))
    mario, luigi = p.hit_streak["Mario"], p.hit_streak["Luigi"]
    assert (mario["rate"], luigi["rate"]) == (0.75, 0.25)
    assert mario["hot_odds"] == pytest.approx(0.75 ** 10) and mario["cold_odds"] is None
    assert luigi["cold_odds"] == pytest.approx(0.75 ** 10) and luigi["hot_odds"] is None
    assert (mario["hot"], mario["cold"], luigi["hot"], luigi["cold"]) == (True, False, False, True)
    # Ten straight is only a streak when the bar is lower than its odds.
    monkeypatch.setattr(career, "STREAK_ODDS", 0.05)
    p = season(_batters(Mario="H" * 10, Luigi="-" * 10))
    assert (p.hit_streak["Mario"]["hot"], p.hit_streak["Luigi"]["cold"]) == (False, False)


def test_the_same_streak_is_likelier_for_a_better_hitter(season, monkeypatch):
    monkeypatch.setattr(career, "STREAK_ODDS", 0.30)
    # Both are on 3 straight games with a hit, but Mario hits in 13 games of 14 and Luigi in 8.
    p = season(_batters(Mario="H" * 10 + "-HHH", Luigi="-H" * 5 + "-HHH"))
    mario, luigi = p.hit_streak["Mario"], p.hit_streak["Luigi"]
    assert mario["current"] == luigi["current"] == 3 and mario["rate"] > luigi["rate"]
    assert mario["hot_odds"] == pytest.approx(mario["rate"] ** 3) and mario["hot_odds"] > career.STREAK_ODDS
    assert luigi["hot_odds"] < career.STREAK_ODDS
    assert (mario["hot"], luigi["hot"]) == (False, True)


def test_hot_and_cold_are_in_the_trophies_payload(season, monkeypatch):
    p = season(_batters(Mario="H" * 10, Luigi="-" * 10))
    monkeypatch.setattr(career, "_pass", lambda conn, bs: p)
    by_char = {s["char"]: s for s in career.trophies(None, None)["streaks"]["hitting"]}
    assert {"hitless", "ab_games", "hit_games", "rate", "hot_odds", "cold_odds", "hot", "cold"} <= by_char["Mario"].keys()
    assert by_char["Mario"]["hot"] is True and by_char["Luigi"]["cold"] is True


def test_a_tied_hit_streak_doesnt_replace_the_first(season):
    p = season(_batters(Mario="HHH-HHH"))
    best = p.hit_streak["Mario"]
    assert best["best"] == 3 and best["best_end"]["game_id"] == 3
    assert p.best["hit_streak"]["game_id"] == 3  # the records book names the same streak


def test_a_tied_winning_streak_doesnt_replace_the_first(season):
    p = season([{"result": r} for r in "WWLWW"])
    best = p.result_streak["best_win"]
    assert (best["games"], best["start"]["game_id"], best["end"]["game_id"]) == (2, 1, 2)
    assert p.best["win_streak"]["game_id"] == best["end"]["game_id"]  # the Trophies tile and the record agree
    p = season([{"result": r} for r in "LLWLL"])
    best = p.result_streak["best_loss"]
    assert (best["games"], best["start"]["game_id"], best["end"]["game_id"]) == (2, 1, 2)


def test_a_chase_is_own_only_when_the_current_streak_holds_the_record(season):
    def chase(p):
        return next(c for c in p.chases() if c["key"] == "hit_streak")

    # Mario's second 3-game streak only ties the record his first one holds.
    c = chase(season(_batters(Mario="HHH-HHH")))
    assert (c["current"], c["record"], c["own"]) == (3, 3, False)
    # One more hit and the record is the streak he is on.
    c = chase(season(_batters(Mario="HHH-HHHH")))
    assert (c["current"], c["record"], c["own"]) == (4, 4, True)


def test_a_record_broken_the_night_it_was_set_is_in_the_summary(season):
    p = season([{"runs": 3}, {"runs": 2}, {"runs": 5}, {"runs": 1}, {"runs": 6}, {"runs": 7}])

    def runs(ids):
        return [r for r in p.records_set_in(ids) if r["key"] == "runs"]

    [r] = runs({1, 2, 3})  # game 1 set the first value, game 3 broke it
    assert (r["game_id"], r["value"], r["prev"]["value"]) == (3, 5, 3)
    assert [r["value"] for r in runs({3})] == [5]  # game_context(game 3) says the same
    assert runs({1, 2}) == []  # a first value breaks nothing
    [r] = runs({5, 6})  # two breaks in a night: the record it broke is the one before the night
    assert (r["value"], r["prev"]["value"]) == (7, 5)
