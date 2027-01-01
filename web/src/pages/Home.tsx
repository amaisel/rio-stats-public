import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ApiError, useApi, type GameDetail, type RecordData, type Session, type Trophies } from "../api";
import { Scoreboard } from "../components/Scoreboard";
import { Async, ErrorBox, Loading, settled } from "../components/Status";
import { TopPlays } from "../components/GameParts";
import { Chases } from "../components/Chases";
import { Tonight } from "../components/Tonight";
import { WpChart } from "../components/WpChart";
import { shortDate, signed } from "../format";

function RunDiff({ record }: { record: RecordData }) {
  const data = record.timeline.map((t, i) => ({ ...t, n: i + 1 }));
  return (
    <ResponsiveContainer width="100%" height={200}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -20 }} barCategoryGap="20%">
        <CartesianGrid vertical={false} stroke="var(--line)" />
        <XAxis dataKey="n" tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={{ stroke: "var(--line-strong)" }} tickLine={false} />
        <YAxis allowDecimals={false} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
        <ReferenceLine y={0} stroke="var(--line-strong)" />
        <Tooltip
          cursor={{ fill: "var(--line)", opacity: 0.5 }}
          content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const d = payload[0].payload as (typeof data)[number];
            return (
              <div className="chart-tip">
                <div className="tip-title">Game {d.n}: {d.result === "W" ? "Win" : d.result === "L" ? "Loss" : "Tie"} vs {d.opponent}</div>
                {shortDate(d.date)} · {d.stadium} · run diff {signed(d.run_diff)}
              </div>
            );
          }}
        />
        <Bar dataKey="run_diff" radius={[4, 4, 4, 4]} isAnimationActive={false}>
          {data.map((d) => (
            <Cell key={d.game_id} fill={d.run_diff >= 0 ? "var(--win)" : "var(--loss)"} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Home() {
  const latest = useApi<GameDetail>("/api/latest", 30_000);
  const record = useApi<RecordData>("/api/record", 30_000);
  const sessions = useApi<Session[]>("/api/sessions?last=1", 30_000);
  const trophies = useApi<Trophies>("/api/trophies", 30_000);

  // One message for the whole page, not one per panel, until there is a game to show.
  if (!latest.data) {
    if (latest.error instanceof ApiError && latest.error.status === 404) {
      return (
        <section className="panel empty-state">
          <h1>No games yet</h1>
          <p>Finish a game in Project Rio and your recap, record and win-probability chart show up here.</p>
          <p className="small muted">This page checks for new games every 30 seconds.</p>
        </section>
      );
    }
    return latest.error ? <ErrorBox error={latest.error} /> : <Loading />;
  }
  // The chases and tonight's block sit between panels: wait for them so nothing below
  // gets pushed down when they arrive.
  if (!settled(record, sessions, trophies)) return <Loading />;

  return (
    <div className="stack">
      <Async state={latest}>
        {(d) => (
          <Scoreboard detail={d} title="Latest game" headline={d.story.headline}>
            <nav className="tabs" aria-label="Latest game">
              <Link to={`/games/${d.game.game_id}`} className="tab-link primary"><span>Open the recap</span></Link>
              <Link to={`/games/${d.game.game_id}?tab=plays`} className="tab-link"><span>Plays</span></Link>
              <Link to={`/games/${d.game.game_id}?tab=box`} className="tab-link"><span>Box score</span></Link>
            </nav>
          </Scoreboard>
        )}
      </Async>

      <Async state={record}>
        {(r) => (
          <dl className="season" aria-label="Season so far">
            <div><dt>Record</dt><dd>{r.W}–{r.L}{r.T ? `–${r.T}` : ""}</dd></div>
            <div><dt>Streak</dt><dd>{r.streak || "—"}</dd></div>
            <div><dt>Run differential</dt><dd className={r.run_diff >= 0 ? "" : "delta-down"}>{signed(r.run_diff)}</dd></div>
            <div><dt>Games</dt><dd>{r.W + r.L + r.T}</dd></div>
            <div className="season-links">
              <Link to="/games">All games</Link>
              <Link to="/trophies">Trophies</Link>
            </div>
          </dl>
        )}
      </Async>

      {trophies.data && <Chases chases={trophies.data.chases} />}
      {sessions.data?.[0] && <Tonight session={sessions.data[0]} trophies={trophies.data} />}

      <div className="grid grid-2">
        <Async state={latest}>
          {(d) => (
            <section className="panel">
              <div className="panel-head"><h2>How the last game swung</h2></div>
              <WpChart detail={d} />
            </section>
          )}
        </Async>
        <Async state={latest}>
          {(d) => (
            <section className="panel">
              <div className="panel-head"><h2>Biggest plays</h2><span className="note">by win probability added</span></div>
              <TopPlays plays={d.top_plays} mySide={d.game.my_side} />
            </section>
          )}
        </Async>
      </div>

      <Async state={record}>
        {(r) => (
          <section className="panel">
            <div className="panel-head">
              <h2>Run differential by game</h2>
              <span className="note">oldest to newest · green = won or tied, red = lost</span>
            </div>
            {r.timeline.length ? <RunDiff record={r} /> : <p className="muted">Play a game to start your record.</p>}
          </section>
        )}
      </Async>
    </div>
  );
}
