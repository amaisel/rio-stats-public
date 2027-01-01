"""FastAPI app: read-only /api/* plus the built dashboard (web/dist) with SPA fallback."""

import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from . import career, queries
from .baselines import BaselineSet, load
from .config import REPO_ROOT, Settings
from .db import connect
from .ingest import ensure_fresh

WEB_DIST = REPO_ROOT / "web" / "dist"


def create_app(settings: Settings, web_dist: Path = WEB_DIST,
               *, demo: bool = False) -> FastAPI:
    app = FastAPI(title="rio-stats")
    cache: dict = {"mtime": None, "b": None}

    def baselines() -> BaselineSet | None:
        p = settings.baselines_read_path
        mtime = p.stat().st_mtime_ns if p.exists() else None
        if mtime != cache["mtime"]:
            cache.update(mtime=mtime, b=load(p))
        return cache["b"]

    def db():
        if demo:
            conn = sqlite3.connect(f"{settings.local_db.as_uri()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            return conn
        ensure_fresh(settings)
        return connect(settings.local_db)

    def found(data):
        if data is None:
            raise HTTPException(404, "not found")
        return data

    @app.exception_handler(FileNotFoundError)
    async def missing_folder(_: Request, exc: FileNotFoundError):
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.get("/api/latest")
    def latest():
        return found(queries.latest(db(), baselines()))

    @app.get("/api/games")
    def games(last: int | None = None, vs: str | None = None, stadium: str | None = None,
              since: str | None = None, until: str | None = None):
        try:
            conn = db()
            games = queries.list_games(conn, last=last, vs=vs, stadium=stadium, since=since, until=until)
            return career.with_stories(conn, baselines(), games)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/games/{game_id}")
    def game(game_id: int):
        return found(queries.game_detail(db(), game_id, baselines()))

    Side = Literal["mine", "opp", "all"] | None

    def side_of(side: Side, mine: bool) -> str | None:
        """`side` wins; the older `mine=true` flag still works."""
        if side:
            return None if side == "all" else side
        return "mine" if mine else None

    @app.get("/api/characters")
    def characters(side: Side = None, mine: bool = False):
        return queries.characters(db(), baselines(), side=side_of(side, mine))

    @app.get("/api/characters/{name}")
    def character(name: str, side: Side = None, mine: bool = False):
        return found(queries.character(db(), baselines(), name, side=side_of(side, mine)))

    @app.get("/api/fielding")
    def fielding(side: Side = None):
        return queries.fielding(db(), baselines(), side=side_of(side, True))

    @app.get("/api/hitting")
    def hitting(side: Side = None, mine: bool = True, char: str | None = None):
        return queries.hitting(db(), side=side_of(side, mine), char=char, bs=baselines())

    @app.get("/api/pitching")
    def pitching(side: Side = None, char: str | None = None, game: int | None = None,
                 team: Literal["away", "home"] | None = None):
        """One pitcher's arsenal and sequencing: a game's (`game`, `team`) or every game's,
        your pitchers by default (`side=opp` for the CPU's)."""
        pick = None if side == "all" else (side or "mine")
        return found(queries.pitching(db(), baselines(), side=pick, char=char, game_id=game, team=team))

    @app.get("/api/pitching/stats")
    def pitching_stats(side: Side = None):
        """Overall and advanced pitching: the staff and each pitcher (your side by default)."""
        return queries.pitching_stats(db(), baselines(), side=None if side == "all" else (side or "mine"))

    @app.get("/api/team")
    def team(side: Side = None):
        """A side's totals over every game: record, batting, pitching, fielding, WPA."""
        return queries.team_stats(db(), baselines(), side=None if side == "all" else (side or "mine"))

    @app.get("/api/parks")
    def parks():
        return queries.park_tour(db(), baselines())

    @app.get("/api/lineup")
    def lineup(side: Side = None, mine: bool = True):
        return queries.lineup_slots(db(), side=side_of(side, mine))

    @app.get("/api/record")
    def record():
        return queries.record(db())

    @app.get("/api/trophies")
    def trophies():
        return career.trophies(db(), baselines())

    @app.get("/api/sessions")
    def sessions(last: int | None = None):
        return career.sessions(db(), baselines(), last=last)

    @app.get("/api/games/{game_id}/context")
    def game_context(game_id: int):
        return found(career.game_context(db(), baselines(), game_id))

    @app.get("/api/leaders")
    def leaders(stat: str = "wOBA", min_pa: int = 20, min_outs: int = 30, side: Side = None, mine: bool = False):
        return queries.leaders(db(), baselines(), stat=stat, min_pa=min_pa, min_outs=min_outs,
                               side=side_of(side, mine))

    @app.get("/api/baselines")
    def get_baselines():
        bs = baselines()
        if not bs:
            return {"pool": None, "weights": None, "pools": []}
        b = bs.main
        return {"pool": b.pool, "weights": b.weights.to_dict(), "fip_const": b.fip_const,
                "re24": b.re24, "linear_weights": b.linear_weights, "pools": queries.pool_summary(bs),
                "league": {k: v for k, v in b.league.items() if k != "chars"}, "fences": bs.fences}

    @app.get("/api/dataset")
    def dataset():
        return {"demo": demo}

    @app.get("/api/{rest:path}")
    def api_404(rest: str):
        raise HTTPException(404, f"unknown endpoint /api/{rest}")

    @app.get("/{path:path}")
    def spa(path: str):
        index = web_dist / "index.html"
        target = (web_dist / path).resolve()
        if path and target != index.resolve() and target.is_file() and web_dist.resolve() in target.parents:
            return FileResponse(target)
        if not index.exists():
            return JSONResponse({"detail": "dashboard not built: run `npm run build` in web/"}, 503)
        # It names the hashed bundle, so a browser that keeps it keeps the old dashboard after a restart.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


def serve(settings: Settings | None = None, *, host: str = "127.0.0.1", port: int | None = None) -> None:
    import uvicorn

    if settings is not None:
        if host != "127.0.0.1":
            raise ValueError("Local game data requires the loopback interface")
        uvicorn.run(create_app(settings), host=host, port=port or settings.port)
        return

    from .demo import prepare_demo

    with TemporaryDirectory(prefix="rio-stats-demo-") as directory:
        demo = prepare_demo(Path(directory))
        uvicorn.run(create_app(demo, demo=True), host=host, port=port or demo.port)
