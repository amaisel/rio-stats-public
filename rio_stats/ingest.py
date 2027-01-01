"""Ingest local Project Rio stat files into data/rio.db."""

import hashlib
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import Settings
from .db import connect, get_meta, set_meta, write_game
from .parse import PARSE_VERSION, parse_game, stat_game_id

PATTERNS = ("decoded.*.json", "quit.decode.*.json")


@dataclass
class IngestResult:
    new_game_ids: list[int] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _check_dirs(settings: Settings) -> list[Path]:
    """The configured stat input folders, whichever exist."""
    dirs = list(dict.fromkeys(d for d in (settings.stats_dir, settings.games_dir) if d.is_dir()))
    if not dirs:
        raise FileNotFoundError(f"Project Rio stat folder not found: {settings.stats_dir} (set RIO_STATS_DIR)")
    return dirs


def stat_files(folder: Path) -> list[Path]:
    return sorted({p for pat in PATTERNS for p in folder.glob(pat)})


def ingest(settings: Settings, *, rebuild: bool = False) -> IngestResult:
    folders = _check_dirs(settings)
    if rebuild and settings.local_db.exists():
        settings.local_db.unlink()
    conn = connect(settings.local_db)
    # A parser change re-reads every file once, so existing games pick it up.
    reparse = get_meta(conn, "parse_version") != str(PARSE_VERSION)
    logged = {} if reparse else {r["file_path"]: r for r in conn.execute("SELECT * FROM ingest_log")}
    result = IngestResult()

    candidates: dict[int, list[tuple[Path, int, str, dict]]] = {}
    for path in (p for folder in folders for p in stat_files(folder)):
        mtime = path.stat().st_mtime_ns
        prev = logged.get(str(path))
        if prev and prev["mtime_ns"] == mtime:
            continue
        raw = path.read_bytes()
        sha = hashlib.sha1(raw).hexdigest()
        if prev and prev["sha1"] == sha:
            continue
        try:
            d = json.loads(raw)
            gid = stat_game_id(d)
        except (ValueError, TypeError, AttributeError) as exc:
            print(f"rio: skipping unreadable {path.name}: {exc}", file=sys.stderr)
            result.skipped.append(path.name)
            continue
        candidates.setdefault(gid, []).append((path, mtime, sha, d))

    existing = {r["game_id"]: r["n_events"] for r in conn.execute("SELECT game_id, n_events FROM games")}
    for gid, cands in sorted(candidates.items()):
        path, _, _, d = max(cands, key=lambda c: len(c[3].get("Events") or []))
        try:
            rec = parse_game(d, source="local", me=settings.me, file_path=str(path))
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            print(f"rio: skipping malformed {path.name}: {exc!r}", file=sys.stderr)
            result.skipped += [p.name for p, *_ in cands]
            continue
        if gid not in existing or rec.game["n_events"] > existing[gid] or rebuild or reparse:
            # A digits-only hex ID could have been stored as decimal by the old parser.
            write_game(conn, rec, prior_paths=[str(p) for p, *_ in cands] if reparse else ())
            if gid not in existing:
                result.new_game_ids.append(gid)
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO ingest_log VALUES (?, ?, ?, ?, ?)",
                [(str(p), m, s, gid, int(time.time())) for p, m, s, _ in cands],
            )
    set_meta(conn, "parse_version", PARSE_VERSION)
    conn.close()
    return result


def _folder_signature(folders: list[Path]) -> str:
    files = [f for folder in folders for f in folder.glob("*.json")]
    newest = max((f.stat().st_mtime_ns for f in files), default=0)
    return f"{newest}:{len(files)}"


def ensure_fresh(settings: Settings) -> IngestResult | None:
    """Ingest only if the stat folders changed since the last check (one scandir each otherwise)."""
    sig = f"{PARSE_VERSION}:{_folder_signature(_check_dirs(settings))}"
    conn = connect(settings.local_db)
    unchanged = get_meta(conn, "folder_sig") == sig
    conn.close()
    if unchanged:
        return None
    result = ingest(settings)
    conn = connect(settings.local_db)
    set_meta(conn, "folder_sig", sig)
    conn.close()
    return result
