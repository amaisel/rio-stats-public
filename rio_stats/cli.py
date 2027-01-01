"""`rio` command line. Prints JSON by default for scripting."""

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict

from . import career, queries
from .baselines import load
from .config import get_settings
from .db import connect
from .ingest import ensure_fresh, ingest


def _emit(data, table: bool = False) -> None:
    if table and isinstance(data, list) and data and isinstance(data[0], dict):
        flat = [{k: v for k, v in row.items() if not isinstance(v, (dict, list))} for row in data]
        cols = list(flat[0])
        widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in flat)) for c in cols}
        print("  ".join(c.ljust(widths[c]) for c in cols))
        for r in flat:
            print("  ".join(str(r.get(c, "")).ljust(widths[c]) for c in cols))
        return
    json.dump(data, sys.stdout, indent=2, default=str)
    print()


AUDITS = ("cutoffs", "re24", "parks", "shrinkage")


def _audit(args, s) -> None:
    """`rio audit`: read-only, on community.db when it exists, else your games."""
    from . import audit

    which = args.db or ("community" if s.community_db.exists() else "local")
    if which == "local":
        ensure_fresh(s)
    path = s.local_db if which == "local" else s.community_db
    if not path.exists():
        print(f"rio: {path} does not exist; run `rio {'sync-community' if which == 'community' else 'ingest'}` first",
              file=sys.stderr)
        sys.exit(2)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    bs = load(s.baselines_read_path)
    data = {"cutoffs": lambda: audit.cutoffs(conn), "re24": lambda: audit.re24(conn, bs),
            "parks": lambda: audit.parks(conn),
            "shrinkage": lambda: audit.shrinkage(conn, bs.main.weights if bs else None)}[args.check]()
    head = {"db": which}
    if which == "local":
        head["note"] = "your games only: a smoke test; run it with --db community for the reference pool"
    data = {**head, **data}
    if not args.table:
        return _emit(data)
    for k, v in data.items():
        if k != "rows":
            print(f"{k}: {json.dumps(v, default=str) if isinstance(v, (dict, list)) else v}")
    _emit(queries._round(data["rows"], 3), True)


def _pitching_table(data: dict) -> None:
    b = data["breakdown"]
    print("pitchers: " + ", ".join(f"{p['char']} ({p['pitches']})" for p in data["pitchers"]))
    if not b:
        print("no pitches")
        return
    print(f"{b['pitcher']}: {b['pitches']} pitches, {b['batters']} batters, {b['games']} game{'' if b['games'] == 1 else 's'}")
    for read in (b["arsenal"]["read"], b["sequencing"]["read"]):
        if read:
            print(read)
    cols = ("pitch", "thrown", "usage", "speed", "swing_pct", "whiff_pct", "pa", "h", "avg", "xba", "k", "hr")
    _emit(queries._round([{k: t.get(k) for k in cols} for t in b["arsenal"]["types"]]
                         + [{"pitch": "All", **{k: b["arsenal"]["all"].get(k) for k in cols[1:]}, "usage": 1}], 3), True)
    for grp in b["sequencing"]["groups"]:
        print(f"\n{grp['title']}")
        for r in grp["rows"]:
            dots = "  ".join(f"{d['pitch']} {round(d['usage'] * 100)}% "
                             f"{'-' if d['xba'] is None else format(d['xba'], '.3f')}/{d['xba_ab']}"
                             for d in r["dots"])
            print(f"  {r['label']} ({r['n']}): {dots}")


def _side_args(p: argparse.ArgumentParser) -> None:
    side = p.add_mutually_exclusive_group()
    side.add_argument("--mine", action="store_true", help="only the side you played")
    side.add_argument("--opp", action="store_true", help="only the side you played against")


def _side(args) -> str | None:
    return "mine" if getattr(args, "mine", False) else "opp" if getattr(args, "opp", False) else None


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--table", action="store_true", default=argparse.SUPPRESS,
                        help="print lists as a text table")
    p = argparse.ArgumentParser(prog="rio", description="Project Rio stat analysis", parents=[common])
    sub = p.add_subparsers(dest="cmd", required=True)
    _add = sub.add_parser
    sub.add_parser = lambda *a, **k: _add(*a, parents=[common], **k)  # every subcommand accepts --table
    sub.add_parser("latest", help="recap of the newest game")
    g = sub.add_parser("games", help="list games")
    g.add_argument("--last", type=int)
    g.add_argument("--vs", help="only games against this player")
    g.add_argument("--stadium")
    g.add_argument("--since", help="local date YYYY-MM-DD (inclusive) or YYYY-MM-DDTHH:MM")
    g.add_argument("--until", help="local date YYYY-MM-DD (inclusive) or YYYY-MM-DDTHH:MM")
    g = sub.add_parser("game", help="one game in detail")
    g.add_argument("game_id", type=int)
    g = sub.add_parser("char", help="one character's stats")
    g.add_argument("name")
    _side_args(g)
    g = sub.add_parser("chars", help="all characters")
    _side_args(g)
    g = sub.add_parser("hitting", help="contact / batted-ball breakdown (your swings by default)")
    side = g.add_mutually_exclusive_group()
    side.add_argument("--all", action="store_true", help="everyone's swings")
    side.add_argument("--opp", action="store_true", help="your opponents' swings")
    g.add_argument("--char")
    g = sub.add_parser("fielding", help="fielding runs by character and position (your fielders by default)")
    side = g.add_mutually_exclusive_group()
    side.add_argument("--all", action="store_true", help="everyone's fielders")
    side.add_argument("--opp", action="store_true", help="your opponents' fielders")
    g.add_argument("--community", action="store_true", help="the community's rating of each character at each position")
    g = sub.add_parser("pitching", help="one pitcher's arsenal and sequencing (your pitchers by default)")
    g.add_argument("--opp", action="store_true", help="the CPU's pitchers")
    g.add_argument("--char", help="the pitcher (default: most pitches, or your starter with --game)")
    g.add_argument("--game", type=int, help="one game: every pitcher in it, both teams")
    g.add_argument("--overall", action="store_true", help="overall and advanced stats: the staff and each pitcher")
    g = sub.add_parser("team", help="your totals over every game: record, batting, pitching, fielding")
    g.add_argument("--opp", action="store_true", help="your opponents' totals")
    sub.add_parser("record", help="your W/L record")
    sub.add_parser("trophies", help="records book, achievements and streaks")
    g = sub.add_parser("sessions", help="nights of play: record, MVP, feats, records broken")
    g.add_argument("--last", type=int)
    g = sub.add_parser("callouts", help="how often the odds call a play out (lucky, robbed, long shot, fooled)")
    g.add_argument("--last", type=int)
    sub.add_parser("wp-check", help="win probability scored out of sample: calibrated vs the pool, per game")
    sub.add_parser("xba-check", help="hit odds out of sample: xBA cells vs the landing model (and fielding offset)")
    g = sub.add_parser("leaders", help="characters ranked by a stat (WPA, pWPA, wOBA, wRC+, ERA, ...)")
    g.add_argument("--stat", default="wOBA")
    g.add_argument("--min-pa", type=int, default=20, help="minimum PA for batting stats")
    g.add_argument("--min-outs", type=int, default=30, help="minimum outs for pitching stats")
    _side_args(g)
    g = sub.add_parser("audit", help="read-only audits for the community data (cutoffs, re24, parks, shrinkage)")
    g.add_argument("check", choices=AUDITS)
    g.add_argument("--db", choices=("local", "community"), help="default: community when it exists")
    g = sub.add_parser("sql", help="read-only SQL")
    g.add_argument("query")
    g.add_argument("--db", choices=("local", "community"), default="local")
    g = sub.add_parser("ingest", help="ingest local stat files")
    g.add_argument("--rebuild", action="store_true")
    g = sub.add_parser("sync-community", help="pull community games from the Project Rio API")
    g.add_argument("--limit", type=int, default=2000, help="newest N matching games (default 2000)")
    g.add_argument("--since", help="only games that ended on or after this local date (YYYY-MM-DD)")
    g.add_argument("--mode", help="tag set id or name (79 = Base Game + QoL; -1 = no mode = 79)")
    g.add_argument("--backfill-landing", action="store_true",
                   help="instead, re-fetch landing data (fielders) for community games that lack it")
    sub.add_parser("baselines", help="recompute baselines (and count community games without fielder data)")
    g = sub.add_parser("serve", help="run the synthetic demo or serve your own files locally")
    g.add_argument("--port", type=int)
    g.add_argument("--host", default="127.0.0.1", help="bind address for the synthetic demo")
    g.add_argument("--local", action="store_true", help="serve your own stats on the loopback interface")
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.table = getattr(args, "table", False)
    try:
        if args.cmd == "serve":
            from .server import serve

            if args.local and args.host != "127.0.0.1":
                build_parser().error("--local requires --host 127.0.0.1")
            return serve(get_settings() if args.local else None, host=args.host, port=args.port)
        _run(args, get_settings())
    except FileNotFoundError as exc:
        print(f"rio: {exc}", file=sys.stderr)
        sys.exit(1)


def _run(args, s) -> None:
    cmd = args.cmd
    if cmd == "ingest":
        res = ingest(s, rebuild=args.rebuild)
        return _emit({"new_game_ids": res.new_game_ids, "skipped": res.skipped})
    if cmd == "sync-community":
        from . import community

        if args.backfill_landing:
            if args.since or args.mode:
                print("rio: --backfill-landing takes no --since or --mode", file=sys.stderr)
                sys.exit(2)
            try:
                filled = community.backfill_landing(
                    s, progress=lambda i, n: print(f"\r{i}/{n} games", end="", file=sys.stderr))
            except community.SyncLocked as exc:
                print(f"rio: {exc}", file=sys.stderr)
                sys.exit(1)
            print(file=sys.stderr)
            return _emit(asdict(filled))
        try:
            res = community.sync(s, limit=args.limit, since=args.since, mode=args.mode,
                                 progress=lambda i, n: print(f"\r{i}/{n}", end="", file=sys.stderr))
        except (community.SyncLocked, community.ApiError, ValueError) as exc:
            print(f"rio: {exc}", file=sys.stderr)
            sys.exit(1)
        print(file=sys.stderr)
        return _emit({"new": res.new, "failed": res.failed})
    if cmd == "baselines":
        from .community import fielder_coverage, refresh_baselines

        bs = refresh_baselines(s)
        b = bs.main
        fielders = fielder_coverage(connect(s.community_db))
        if fielders["without_fielders"]:
            print(f"rio: {fielders['without_fielders']} of {fielders['games']} community games have no fielder "
                  "data; `rio sync-community --backfill-landing` fetches it", file=sys.stderr)
        return _emit({"pool": b.pool, "weights": b.weights.to_dict(), "fip_const": b.fip_const,
                      "re24": b.re24, "pools": queries.pool_summary(bs), "community_fielder_data": fielders})
    if cmd == "audit":
        return _audit(args, s)
    if cmd == "sql":
        path = s.local_db if args.db == "local" else s.community_db
        if args.db == "local":
            ensure_fresh(s)
        if not path.exists():
            hint = "run `rio sync-community` first" if args.db == "community" else "run `rio ingest` first"
            print(f"rio: {path} does not exist; {hint}", file=sys.stderr)
            sys.exit(2)
        try:
            return _emit(queries.read_only_sql(path, args.query), args.table)
        except (ValueError, sqlite3.Error) as exc:
            print(f"rio: {exc}", file=sys.stderr)
            sys.exit(2)

    ensure_fresh(s)
    conn = connect(s.local_db)
    bs = load(s.baselines_read_path)
    if cmd == "latest":
        data = queries.latest(conn, bs)
    elif cmd == "games":
        try:
            data = queries.list_games(conn, last=args.last, vs=args.vs, stadium=args.stadium,
                                      since=args.since, until=args.until)
        except ValueError as exc:
            print(f"rio: {exc}", file=sys.stderr)
            sys.exit(2)
    elif cmd == "game":
        data = queries.game_detail(conn, args.game_id, bs)
    elif cmd == "char":
        data = queries.character(conn, bs, args.name, side=_side(args))
    elif cmd == "chars":
        data = queries.characters(conn, bs, side=_side(args))
    elif cmd == "hitting":
        side = None if args.all else "opp" if args.opp else "mine"
        data = queries.hitting(conn, side=side, char=args.char, bs=bs)
    elif cmd == "fielding":
        data = queries.fielding(conn, bs, side=None if args.all else "opp" if args.opp else "mine")
        if args.community:
            data = [{"char": c, "pos": p, "batters": r["batters"], "per100": r["per100"],
                     "regressed": r["regressed"]["per100"]} for c, d in data["community"].items() for p, r in d.items()]
        elif args.table:
            print(f"fielding runs per 100 batters; community: {data['baseline']}")
            data = [{"char": r["char"], "pos": r["pos"], "batters": r["batters"], "balls": r["balls"],
                     "hits_saved": r["hits_saved"], "range": r["range_runs"], "arm": r["arm_runs"], "dp": r["dp_runs"],
                     "runs": r["runs"], "errors": r["errors"], "per100": r["per100"],
                     "community": (r["community"] or {}).get("regressed", {}).get("per100"),
                     "best_guess": r["regressed"]["per100"]} for r in data["rows"]]
    elif cmd == "pitching" and args.overall:
        data = queries.pitching_stats(conn, bs, side="opp" if args.opp else "mine")
        if args.table:
            data = [{"char": p["char"], "G": p["games"], "IP": round(p["pitching"]["IP"], 1),
                     **{k: p["pitching"][k] for k in ("ERA", "FIP", "ERA_minus", "FIP_minus", "WHIP", "K_pct", "BB_pct",
                                                      "HR9", "BABIP", "LOB_pct")},
                     "oppAVG": p["against"]["AVG"], "oppwOBA": p["against"]["wOBA"], "xBA": p["pitches"]["xBA"],
                     "whiff": p["pitches"]["whiff_pct"], "chase": p["pitches"]["chase_pct"], "WPA": p["wpa"]}
                    for p in [data["team"], *data["pitchers"]]]
    elif cmd == "team":
        data = queries.team_stats(conn, bs, side="opp" if args.opp else "mine")
    elif cmd == "pitching":
        data = queries.pitching(conn, bs, side="opp" if args.opp else "mine", char=args.char, game_id=args.game)
        if args.table and data:
            _pitching_table(data)
            return
    elif cmd == "record":
        data = queries.record(conn)
    elif cmd == "trophies":
        data = career.trophies(conn, bs)
    elif cmd == "sessions":
        data = career.sessions(conn, bs, last=args.last)
    elif cmd == "callouts":
        data = career.callouts(conn, bs, last=args.last)
        if args.table:
            print(f"{data['games']} games")
            data = data["kinds"]
    elif cmd == "wp-check":
        data = queries.wp_check(conn, bs)
        if args.table:
            print(" ".join(f"{k} {v}" for k, v in data["totals"].items()))
            data = data["games"]
    elif cmd == "xba-check":
        data = queries.xba_check(conn, bs)
        if args.table:
            for k in ("training", "balls", "games", "offsets"):
                print(f"{k}: {data[k]}")
            _emit(data["rows"], True)
            _emit(data["luck"], True)
            data = data["callouts"]
    elif cmd == "leaders":
        data = queries.leaders(conn, bs, stat=args.stat, min_pa=args.min_pa, min_outs=args.min_outs,
                               side=_side(args))
    else:
        raise SystemExit(f"unknown command {cmd}")
    if data is None:
        print("rio: not found", file=sys.stderr)
        sys.exit(1)
    _emit(data, args.table)


if __name__ == "__main__":
    main()
