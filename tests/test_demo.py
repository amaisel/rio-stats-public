from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from rio_stats import cli
from rio_stats.baselines import load
from rio_stats.db import connect
from rio_stats.demo import DEMO_TEAM, OPPONENTS, prepare_demo
from rio_stats.server import create_app


@pytest.fixture(scope="module")
def demo_settings(tmp_path_factory):
    return prepare_demo(tmp_path_factory.mktemp("demo"))


def test_reference_pool_is_separate_from_the_demo_season(demo_settings):
    baseline = load(demo_settings.baselines_path).main
    assert baseline.pool["games"] == 160
    assert baseline.re24 and baseline.run_dist and baseline.xba and baseline.fielding
    with closing(connect(demo_settings.local_db)) as db:
        games = db.execute("SELECT * FROM games ORDER BY game_id").fetchall()
        assert [game["game_id"] for game in games] == list(range(1, 17))
        for game in games:
            demo_side = game["my_side"]
            opponent_side = "home" if demo_side == "away" else "away"
            assert game[f"{demo_side}_player"] == DEMO_TEAM
            assert game[f"{opponent_side}_player"] in OPPONENTS
            assert game["file_path"] is None
            scores = db.execute(
                "SELECT batting_team, SUM(runs_on_play) FROM events WHERE game_id = ? GROUP BY batting_team",
                (game["game_id"],),
            ).fetchall()
            assert dict(scores) == {"away": game["away_score"], "home": game["home_score"]}


def test_public_dashboard_serves_demo_analyses(demo_settings, tmp_path):
    (tmp_path / "index.html").write_text("<main>Rio Stats</main>")
    client = TestClient(create_app(demo_settings, tmp_path, demo=True))
    assert client.get("/games/1").text == "<main>Rio Stats</main>"
    assert client.get("/api/dataset").json() == {"demo": True}
    for path in ("latest", "games", "games/1", "games/1/context", "team", "hitting",
                 "pitching", "pitching/stats", "fielding", "characters", "sessions",
                 "trophies", "parks", "baselines"):
        response = client.get(f"/api/{path}")
        assert response.status_code == 200, path
        assert response.json(), path
    assert client.get("/api/checkout").status_code == 404


def test_default_server_ignores_local_configuration(monkeypatch):
    calls = []
    monkeypatch.setenv("RIO_PORT", "invalid")
    monkeypatch.setenv("RIO_STATS_DIR", "/local/example")
    monkeypatch.setattr("rio_stats.server.serve", lambda settings, **kwargs: calls.append((settings, kwargs)))
    cli.main(["serve", "--host", "0.0.0.0", "--port", "9000"])
    assert calls == [(None, {"host": "0.0.0.0", "port": 9000})]
    with pytest.raises(SystemExit) as error:
        cli.main(["serve", "--local", "--host", "0.0.0.0"])
    assert error.value.code == 2
