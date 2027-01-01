"""Export the public, generated demo API responses for static hosting.

Never reads local data, environmental import settings, or community logs.
Run after the Pages-mode frontend build.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from fastapi.testclient import TestClient

from rio_stats.demo import prepare_demo
from rio_stats.server import create_app

SIDES = ("mine", "opp", "all")


def key(path: str, params: dict[str, str] | None = None) -> str:
    """Match the browser's decoded path and sorted parameter pair array."""
    return json.dumps([path, sorted((params or {}).items())], ensure_ascii=False, separators=(",", ":"))


def export_demo(output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    manifest = {}
    with TemporaryDirectory(prefix="rio-static-demo-") as temp:
        settings = prepare_demo(Path(temp))
        with TestClient(create_app(settings, demo=True)) as client:
            def save(path: str, **params: str):
                response = client.get(quote(path, safe="/"), params=params)
                if response.status_code not in (200, 404):
                    raise RuntimeError(f"{path} {params}: {response.status_code}")
                payload = response.content
                filename = hashlib.sha256(payload).hexdigest() + ".json"
                (output / filename).write_bytes(payload)
                manifest[key(path, params)] = {"file": filename, "status": response.status_code}
                return response.json()

            assert save("/api/dataset") == {"demo": True}
            games = save("/api/games")
            assert len(games) == 16
            for path in ("latest", "record", "sessions", "trophies", "parks", "baselines"):
                save(f"/api/{path}")
            save("/api/sessions", last="1")

            all_characters = {c["char"] for c in save("/api/characters", side="all")}
            for side in SIDES:
                for endpoint in ("characters", "team", "lineup", "fielding", "hitting", "pitching/stats", "pitching"):
                    save(f"/api/{endpoint}", side=side)
                # Side switching on a character page may lead to a legitimate 404.
                for char in sorted(all_characters):
                    save(f"/api/characters/{char}", side=side)
                    save("/api/hitting", side=side, char=char)
                    save("/api/pitching", side=side, char=char)

            for game in games:
                game_id = str(game["game_id"])
                save(f"/api/games/{game_id}")
                save(f"/api/games/{game_id}/context")
                pitching = save("/api/pitching", game=game_id)
                for pitcher in pitching["pitchers"]:
                    save("/api/pitching", game=game_id, char=pitcher["char"], team=pitcher["team"])

    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("web/dist/demo"))
    args = parser.parse_args()
    entries = export_demo(args.output)
    print(f"Exported {len(entries)} API responses to {args.output}")
