"""Incremental sync of community games from the public Project Rio API."""

import fcntl
import gzip
import json
import os
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time as dtime
from pathlib import Path

import httpx

from .baselines import BASE_GAME_TAG_SET, NO_MODE, compute_baseline_set, normalize_tag_set, save
from .config import Settings
from .db import CONTACT_COLS, connect, get_meta, set_meta, write_game
from . import codes
from .codes import name
from .parse import (
    CHARGE_TYPE_23, POSITION_COLS, RESULT_OF_AB_23, _roster, contact_from_landing,
    pa_outcome, parse_game, positions_from, uses_23_format,
)

LANDING_CHUNK = 50
TAG_SET_NAMES = {79: "Base Game + QoL", 222: "SLAMB Season 2", 223: "S15 Superstars Off", 224: "S15 Superstars On"}


class ApiError(Exception):
    pass


class SyncLocked(Exception):
    """Another sync holds data/sync.lock."""


@contextmanager
def sync_lock(settings: Settings) -> Iterator[None]:
    """Exclusive, non-blocking lock so overlapping syncs never share the cache or the API."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    with open(settings.data_dir / "sync.lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SyncLocked("a community sync is already running") from exc
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def sync_running(settings: Settings) -> bool:
    try:
        with sync_lock(settings):
            return False
    except SyncLocked:
        return True


def _read_cache(path: Path) -> dict | None:
    """Cached raw stat file, or None (and the bad file removed) if it can't be read."""
    if not path.exists():
        return None
    try:
        return json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, EOFError, ValueError):
        path.unlink(missing_ok=True)
        return None


def _write_cache(path: Path, stat: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(stat).encode()))
    os.replace(tmp, path)


class RioApi:
    """Polite client: one request at a time, min_interval apart, retries on 5xx/timeouts."""

    def __init__(self, base: str, client: httpx.Client | None = None, min_interval: float = 0.5,
                 backoff: tuple[float, ...] = (1, 2, 4)):
        self.client = client or httpx.Client(base_url=base, timeout=60)
        self.min_interval = min_interval
        self.backoff = backoff
        self._last = 0.0

    def _get(self, path: str, params) -> dict:
        for attempt in range(len(self.backoff) + 1):
            wait = self._last + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                resp = self.client.get(path, params=params)
            except httpx.TransportError as exc:
                err: Exception = exc
            else:
                if resp.status_code < 500:
                    if resp.status_code != 200:
                        raise ApiError(f"{path} {params} -> HTTP {resp.status_code}")
                    try:
                        return resp.json()
                    except ValueError as exc:
                        raise ApiError(f"{path} {params} -> non-JSON response") from exc
                err = ApiError(f"{path} {params} -> HTTP {resp.status_code}")
            if attempt < len(self.backoff):
                time.sleep(self.backoff[attempt])
        raise ApiError(str(err))

    def games(self, limit: int | bool, **filters) -> list[dict]:
        params = {"limit_games": limit, **{k: v for k, v in filters.items() if v is not None}}
        return self._get("/games/", params)["games"]

    def tag_set_name(self, tag_set_id: int) -> str:
        """Each tag set has a Competition tag of the same name, which /games/ filters by."""
        try:
            return self._get(f"/tag_set/{tag_set_id}", None)["Tag Set"][0]["name"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ApiError(f"unexpected /tag_set/{tag_set_id} response") from exc

    def stat_file(self, game_id: int) -> dict:
        return self._get("/recreate_stat_file/", {"game_id": game_id})

    def landing(self, game_ids: list[int]) -> list[dict]:
        return self._get("/landing_data/", [("games", g) for g in game_ids])["Data"]


@dataclass
class SyncResult:
    new: int = 0
    failed: int = 0


def sync(settings: Settings, *, limit: int = 2000, since: str | date | None = None,
         mode: int | str | None = None, api: RioApi | None = None,
         progress: Callable[[int, int], None] | None = None) -> SyncResult:
    """Fetch up to `limit` of the newest community games not synced yet.

    `since` (local date, YYYY-MM-DD) keeps games that ended on or after it; `mode`
    is a tag set id (-1 = no mode, i.e. the base game) or tag set name.
    """
    start_time = _since_epoch(since)
    with sync_lock(settings):
        return _sync(settings, limit=limit, start_time=start_time, mode=mode, api=api, progress=progress)


def _since_epoch(since: str | date | None) -> int | None:
    if since is None or since == "":
        return None
    try:
        day = since if isinstance(since, date) else date.fromisoformat(str(since))
    except ValueError:
        raise ValueError(f"invalid --since {since!r}: use YYYY-MM-DD") from None
    return int(datetime.combine(day, dtime.min).timestamp())


def _mode_filter(api: RioApi, mode: int | str | None) -> tuple[str | None, int | None]:
    """(tag name for the /games/ filter, tag set id to double-check results against)."""
    if mode is None or mode == "":
        return None, None
    try:
        tag_set = normalize_tag_set(int(mode))
    except (TypeError, ValueError):
        return str(mode), None
    return api.tag_set_name(tag_set), tag_set


def fix_swapped_angles(conn) -> None:
    """One-time fix for community.db files synced before angles were unswapped on parse."""
    if get_meta(conn, "angles_unswapped"):
        return
    with conn:
        conn.execute("UPDATE contacts SET vert_angle = horiz_angle, horiz_angle = vert_angle")
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('angles_unswapped', '1')")


def fix_community_outcomes(conn) -> int:
    """One-time re-derivation of fielder's choices and bunts for community.db files synced
    before PARSE_VERSION 6 (community games are never re-parsed): an "Out" that put out a
    base runner is an FC, a "Bunt" is a single, an FC or a sacrifice (parse.pa_outcome).
    Returns the number of events changed."""
    if get_meta(conn, "fc_bunt_outcomes"):
        return 0
    out: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for r in conn.execute("SELECT game_id, event_num, out_type FROM runners "
                          "WHERE slot != 'batter' AND out_type IS NOT NULL AND out_type != 'None'"):
        out[r["game_id"], r["event_num"]].append({"Out Type": r["out_type"]})
    changed = []
    for r in conn.execute("SELECT game_id, event_num, result_of_ab, outs_on_play, pa_outcome FROM events "
                          "WHERE pa_end = 1 AND result_of_ab IN ('Out', 'Bunt')"):
        new = pa_outcome(r["result_of_ab"], None, r["outs_on_play"] or 0, tuple(out[r["game_id"], r["event_num"]]))
        if new != r["pa_outcome"]:
            changed.append((new, r["game_id"], r["event_num"]))
    with conn:
        conn.executemany("UPDATE events SET pa_outcome = ? WHERE game_id = ? AND event_num = ?", changed)
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fc_bunt_outcomes', '1')")
    return len(changed)


def fix_community_23_labels(conn) -> bool:
    """Correct newer games previously synced with the legacy code tables."""
    if get_meta(conn, "rio_23_labels"):
        return False
    versions = [v for (v,) in conn.execute("SELECT DISTINCT version FROM games") if uses_23_format(v)]
    replacements = {
        codes.RESULT_OF_AB[code]: RESULT_OF_AB_23[code] for code in (5, 6, 11, 12)
    }
    case = " ".join("WHEN ? THEN ?" for _ in replacements)
    labels = [label for pair in replacements.items() for label in pair]
    game_filter = "game_id IN (SELECT game_id FROM games WHERE version = ?)"
    with conn:
        for version in versions:
            conn.execute(
                "UPDATE events SET pa_outcome = 'FC' "
                f"WHERE result_of_ab = 'Error - Chem' AND pa_outcome = 'ROE' AND {game_filter}",
                (version,),
            )
            for table, column in (("events", "result_of_ab"), ("contacts", "secondary_result")):
                conn.execute(
                    f"UPDATE {table} SET {column} = CASE {column} {case} ELSE {column} END, "
                    f"charge_type = CASE charge_type WHEN ? THEN ? ELSE charge_type END WHERE {game_filter}",
                    (*labels, codes.CHARGE_TYPE[1], CHARGE_TYPE_23[1], version),
                )
        conn.execute("INSERT INTO meta (key, value) VALUES ('rio_23_labels', '1')")
    return bool(versions)


def backfill_char_positions(conn, raw_dir: Path) -> int:
    """One-time fill of char_positions (time at each position, PARSE_VERSION 8) for
    community games synced before it, from their cached raw files: community games are
    never re-parsed. A game with no readable raw file is skipped. Returns rows written."""
    if get_meta(conn, "char_positions") or not raw_dir.is_dir():
        return 0  # no cache yet: try again next time rather than mark it done
    have = {r[0] for r in conn.execute("SELECT DISTINCT game_id FROM char_positions")}
    rows = []
    for (gid,) in conn.execute("SELECT game_id FROM games WHERE source = 'community'").fetchall():
        if gid in have:
            continue
        stat = _read_cache(raw_dir / f"{gid}.json.gz")
        if not stat:
            continue
        for (team, loc), entry in sorted(_roster(stat).items()):
            char = name(codes.CHAR_NAME, entry.get("CharID"))
            rows += [(gid, team, loc, char, pos, n)
                     for pos, n in positions_from(entry.get("Defensive Stats", {})).items()]
    with conn:
        conn.executemany(f"INSERT OR REPLACE INTO char_positions ({', '.join(POSITION_COLS)}) "
                         f"VALUES ({', '.join('?' * len(POSITION_COLS))})", rows)
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('char_positions', '1')")
    return len(rows)


def _sync(settings: Settings, *, limit: int, start_time: int | None, mode, api: RioApi | None,
          progress: Callable[[int, int], None] | None) -> SyncResult:
    api = api or RioApi(settings.api_base)
    tag, tag_set = _mode_filter(api, mode)
    conn = connect(settings.community_db)
    fix_swapped_angles(conn)
    migrated = fix_community_outcomes(conn)
    labels_migrated = fix_community_23_labels(conn)
    backfill_char_positions(conn, settings.data_dir / "community_raw")
    done = {r[0] for r in conn.execute("SELECT game_id FROM sync_log WHERE status = 'ok'")}
    listed = api.games(limit, start_time=start_time, tag=tag)
    todo = [g for g in listed if int(g["game_id"]) not in done
            and (tag_set is None or g.get("game_mode") in (None, tag_set))]
    result = SyncResult()
    fetched: list[int] = []

    raw_dir = settings.data_dir / "community_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    for i, g in enumerate(todo, 1):
        gid = int(g["game_id"])
        cached = raw_dir / f"{gid}.json.gz"
        try:
            stat = _read_cache(cached)
            fresh = stat is None
            if fresh:
                stat = api.stat_file(gid)
            rec = parse_game(stat, source="community", me=None, tag_set_id=g.get("game_mode"))
            if fresh:
                _write_cache(cached, stat)  # only cache files that parse
            write_game(conn, rec)
            status = "ok"
            fetched.append(gid)
            result.new += 1
        except (ApiError, KeyError, ValueError, TypeError) as exc:
            print(f"rio: community game {gid} failed: {exc}", file=sys.stderr)
            status = "error"
            result.failed += 1
        with conn:
            conn.execute("INSERT OR REPLACE INTO sync_log VALUES (?, ?, ?)", (gid, int(time.time()), status))
        if progress:
            progress(i, len(todo))

    for start in range(0, len(fetched), LANDING_CHUNK):
        chunk = fetched[start:start + LANDING_CHUNK]
        try:
            rows = api.landing(chunk)
        except ApiError as exc:
            print(f"rio: landing data for {len(chunk)} games failed: {exc}", file=sys.stderr)
            continue
        _merge_landing(conn, rows)

    set_meta(conn, "last_sync", int(time.time()))
    conn.close()
    if result.new or migrated or labels_migrated or not settings.baselines_path.exists():
        refresh_baselines(settings)
    return result


def _merge_landing(conn, rows: list[dict]) -> None:
    """Upsert landing rows into contacts, keeping pitch fields from the stat file."""
    with conn:
        versions = dict(conn.execute("SELECT game_id, version FROM games"))
        for row in rows:
            new = contact_from_landing(row, versions.get(int(row["game_id"])))
            old = conn.execute("SELECT * FROM contacts WHERE game_id = ? AND event_num = ?",
                               (new["game_id"], new["event_num"])).fetchone()
            if old:
                new = {c: new[c] if new[c] is not None else old[c] for c in CONTACT_COLS}
            conn.execute(
                f"INSERT OR REPLACE INTO contacts ({', '.join(CONTACT_COLS)}) "
                f"VALUES ({', '.join('?' * len(CONTACT_COLS))})",
                [new[c] for c in CONTACT_COLS],
            )


def games_without_fielders(conn) -> list[int]:
    """Community games whose contacts have no fielder_pos: synced before parse version 4,
    when fielder columns were first read from the landing data."""
    return [r[0] for r in conn.execute("SELECT game_id FROM contacts GROUP BY game_id "
                                       "HAVING COUNT(fielder_pos) = 0 ORDER BY game_id")]


def fielder_coverage(conn) -> dict:
    """How many community games have contacts, and how many of them lack fielder data."""
    games = conn.execute("SELECT COUNT(DISTINCT game_id) FROM contacts").fetchone()[0]
    return {"games": games, "without_fielders": len(games_without_fielders(conn))}


@dataclass
class BackfillResult:
    checked: int = 0  # games without fielder data when it started
    filled: int = 0
    remaining: int = 0  # still without: a failed request, or the server has no fielders for them
    failed: int = 0  # games in requests that failed


def backfill_landing(settings: Settings, *, api: RioApi | None = None,
                     progress: Callable[[int, int], None] | None = None) -> BackfillResult:
    """Re-fetch landing data for community games that have no fielder data and merge it in
    (_merge_landing, as a fresh sync does), LANDING_CHUNK games a request at the API's pace."""
    with sync_lock(settings):
        api = api or RioApi(settings.api_base)
        conn = connect(settings.community_db)
        fix_swapped_angles(conn)  # landing angles arrive unswapped: don't let the fix flip them later
        todo = games_without_fielders(conn)
        result = BackfillResult(checked=len(todo))
        for start in range(0, len(todo), LANDING_CHUNK):
            chunk = todo[start:start + LANDING_CHUNK]
            try:
                _merge_landing(conn, api.landing(chunk))
            except ApiError as exc:
                print(f"rio: landing data for {len(chunk)} games failed: {exc}", file=sys.stderr)
                result.failed += len(chunk)
            if progress:
                progress(start + len(chunk), len(todo))
        result.remaining = len(games_without_fielders(conn))
        result.filled = result.checked - result.remaining
        conn.close()
        return result


def local_tag_sets(local) -> list[int]:
    """Rule sets in your games, most common first, with no-mode games counted as the
    base game (tag set 79 only adds quality-of-life codes)."""
    tags = Counter(
        normalize_tag_set(r[0])
        for r in local.execute("SELECT tag_set_id FROM games WHERE tag_set_id IS NOT NULL")
    )
    return [t for t, _ in tags.most_common()]


def choose_tag_set(local) -> int | None:
    """The rule set to compare against by default: your most common one."""
    tags = local_tag_sets(local)
    return tags[0] if tags else None


def refresh_baselines(settings: Settings):
    local = connect(settings.local_db)
    community = connect(settings.community_db)
    fix_swapped_angles(community)
    fix_community_outcomes(community)
    fix_community_23_labels(community)
    backfill_char_positions(community, settings.data_dir / "community_raw")
    bs = compute_baseline_set([community, local], local_tag_sets=local_tag_sets(local), names=TAG_SET_NAMES)
    save(bs, settings.baselines_path)
    return bs
