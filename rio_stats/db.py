"""SQLite schema and write helpers. Same schema for rio.db and community.db."""

import sqlite3
import time
from collections.abc import Sequence
from pathlib import Path

from .parse import CHAR_COLS, CONTACT_COLS, EVENT_COLS, GAME_COLS, POSITION_COLS, RUNNER_COLS, GameRecord  # noqa: F401

TABLES = {
    "games": (GAME_COLS, ("game_id",)),
    "char_games": (CHAR_COLS, ("game_id", "team", "roster_loc")),
    "events": (EVENT_COLS, ("game_id", "event_num")),
    "contacts": (CONTACT_COLS, ("game_id", "event_num")),
    "runners": (RUNNER_COLS, ("game_id", "event_num", "slot")),
    "char_positions": (POSITION_COLS, ("game_id", "team", "roster_loc", "position")),
}

EXTRA_DDL = """
CREATE TABLE IF NOT EXISTS ingest_log (
    file_path TEXT PRIMARY KEY, mtime_ns INTEGER, sha1 TEXT, game_id INTEGER, ingested_at INTEGER
);
CREATE TABLE IF NOT EXISTS sync_log (game_id INTEGER PRIMARY KEY, fetched_at INTEGER, status TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS events_game ON events(game_id);
CREATE INDEX IF NOT EXISTS char_games_char ON char_games(char);
CREATE INDEX IF NOT EXISTS games_start ON games(start_ts);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    _enable_wal(conn)
    for table, (cols, pk) in TABLES.items():
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(cols)}, PRIMARY KEY ({', '.join(pk)}))"
        )
        _add_missing_columns(conn, table, cols)
    conn.executescript(EXTRA_DDL)
    return conn


def _add_missing_columns(conn: sqlite3.Connection, table: str, cols) -> None:
    """Columns added since the database was created; rows written before read NULL."""
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    for col in cols:
        if col in have:
            continue
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        except sqlite3.OperationalError as exc:
            if "duplicate column" not in str(exc):  # another connection added it first
                raise


def _enable_wal(conn: sqlite3.Connection, attempts: int = 50) -> None:
    """Switching a new database to WAL skips SQLite's busy handler, so two first
    connections at once (the dashboard's parallel requests) can see "locked"."""
    for i in range(attempts):
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or i == attempts - 1:
                raise
            time.sleep(0.02)


def write_game(conn: sqlite3.Connection, rec: GameRecord, *, prior_paths: Sequence[str] = ()) -> None:
    """Replace every row for rec's game in one transaction."""
    gid = rec.game["game_id"]
    rows = {
        "games": [rec.game],
        "char_games": rec.char_games,
        "events": rec.events,
        "contacts": rec.contacts,
        "runners": rec.runners,
        "char_positions": rec.char_positions,
    }
    with conn:
        if prior_paths:
            placeholders = ", ".join("?" for _ in prior_paths)
            old_id = conn.execute(
                f"SELECT game_id FROM games WHERE file_path IN ({placeholders}) AND game_id != ?",
                (*prior_paths, gid),
            ).fetchone()
            if old_id:
                for table in TABLES:
                    conn.execute(f"DELETE FROM {table} WHERE game_id = ?", (old_id[0],))
        for table, (cols, _) in TABLES.items():
            conn.execute(f"DELETE FROM {table} WHERE game_id = ?", (gid,))
            if rows[table]:
                conn.executemany(
                    f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    [tuple(r.get(c) for c in cols) for r in rows[table]],
                )


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value) -> None:
    with conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, str(value)))
