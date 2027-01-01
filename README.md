# Rio Stats

Explore [Project Rio](https://projectrio.app) baseball statistics in a dashboard and through a Python CLI. Rio Stats covers batting, pitching, fielding, play-by-play, and game replays.

## Hosted demo

[Explore the synthetic demo](https://amaisel.github.io/rio-stats-public/). The static site uses precomputed responses from the same synthetic-data Python pipeline; filtering, charts, and replays run in the browser, with no personal data or running backend.

To reproduce the static build after installing dependencies:

```sh
npm --prefix web run build:pages
TZ=UTC uv run --locked python scripts/export_demo.py
python -m http.server 8000 --directory web/dist
```

Open http://localhost:8000 to preview the static demo.

## Run the demo

Requires Python 3.12, uv, and Node.js 22.18 or newer.

```sh
uv sync --locked
npm --prefix web ci
npm --prefix web run build
uv run rio serve
```

Open [the demo](http://127.0.0.1:8765). The demo generates a 16-game fictional season and fits its models on a separate pool of 160 simulated reference games at startup. Use the demo to explore the metrics and how they behave. The displayed rates are illustrative.

To serve the demo on a host, use `uv run rio serve --host 0.0.0.0 --port 8765` after building the frontend. The demo uses temporary storage and takes its inputs from the simulator. The same command works independently of any local import settings.

## Analyze your own games locally

Set `RIO_STATS_DIR` to the folder containing your decoded Project Rio files and `RIO_ME` to the player name Rio records for you. SQLite databases and raw community cache files are written under `data/` by default. Set `RIO_DATA_DIR` to store them elsewhere.

```sh
export RIO_STATS_DIR="/path/to/Project Rio/StatFiles/MarioSuperstarBaseball"
export RIO_ME="your Project Rio name"
uv run rio ingest
uv run rio serve --local
```

The local dashboard binds to the loopback interface. For community comparisons, run `uv run rio sync-community` to fetch Project Rio game data and build baselines locally. Use `--mode 79` for Base Game + QoL, and `--limit` or `--since` to bound a sync. Imported stat files and the raw community cache can contain player names and game identifiers. Keep those files and the generated databases private.

The CLI also provides JSON and table output, including `rio hitting`, `rio pitching --overall`, `rio fielding`, `rio audit re24`, and `rio wp-check`. Run `uv run rio --help` for the full list.

## Analyses and models

- **Run expectancy (RE24)** averages the runs remaining in a half-inning for each base and out state. Average changes in run expectancy produce the linear weights used to calculate wOBA.
- **wRC+, FIP, and park factors** compare each player with the league. wRC+ adjusts for stadium scoring. FIP estimates pitching performance from strikeouts, walks, hit batters, and home runs, using weights derived from the run environment.
- **Expected batting stats** estimate hit probability and total bases from contact type, power, and launch angle. A separate model groups balls by landing direction, distance, and hang time. The odds and luck views compare observed outcomes with those estimates and show sample sizes.
- **Win probability and WPA** use a Markov model based on the runs remaining from each base and out state. The model calibrates the scoring environment to the analyzed games. WPA attributes the change in win probability on each plate appearance to the batter and pitcher.
- **Fielding** estimates runs saved through range, throws, and double plays, with comparisons by position. Small batting, pitching, and fielding samples are regressed toward the reference rates.
- **Game and season views** combine these models with pitch sequencing, replay trajectories, scoring summaries, and achievement tracking.

In local mode, baselines use the selected community rule set when it has enough games and pool across rule sets when the sample is thin. The app uses the imported games to calibrate league rates and scoring. In the demo, references to “community” in the dashboard mean the synthetic reference pool.

## Verification

```sh
uv run pytest
npm --prefix web test
npm --prefix web run build
```
