import { Link } from "react-router-dom";
import { useState } from "react";
import { useApi, type Achievement, type AchievementKind, type HitStreak, type RecordBook, type Trophies as TrophiesData } from "../api";
import { Medal } from "../components/Medal";
import { PageHead } from "../components/PageHead";
import { Async } from "../components/Status";
import { oneIn, recordValue, shortDate, streakNote } from "../format";

/** Hitting streaks shown before "Show all": active ones this long, and the record. */
const MIN_ACTIVE_STREAK = 3;

/** The longest hitting streak going, the likelier-to-end one first on a tie. */
function longestActive(streaks: HitStreak[]): HitStreak | undefined {
  return streaks.filter((s) => s.current > 0)
    .sort((a, b) => b.current - a.current || (a.hot_odds ?? 1) - (b.hot_odds ?? 1))[0];
}

const KINDS: { kind: AchievementKind; title: string; note: string }[] = [
  { kind: "batting", title: "At the plate", note: "one character, one game" },
  { kind: "pitching", title: "On the mound", note: "your pitchers and fielders" },
  { kind: "team", title: "As a team", note: "the whole game" },
  { kind: "dubious", title: "Dubious honors", note: "nobody's proud of these" },
];

const SCOPES: { scope: RecordBook["scope"]; title: string }[] = [
  { scope: "team", title: "Team, single game" },
  { scope: "char", title: "Character, single game" },
  { scope: "play", title: "Single plays" },
  { scope: "streak", title: "Streaks" },
];

function GameLink({ id, children }: { id: number; children: React.ReactNode }) {
  return <Link to={`/games/${id}`}>{children}</Link>;
}

function AchievementCard({ a }: { a: Achievement }) {
  const earned = a.count > 0;
  return (
    <li className={`ach${earned ? "" : " locked"}${a.kind === "dubious" ? " dubious" : ""}`}>
      <Medal code={a.key} kind={a.kind} earned={earned} size={52} title={a.name} />
      <div className="ach-body">
        <div className="ach-name">
          {a.name}
          {earned && a.count > 1 && <span className="ach-count">×{a.count}</span>}
          {a.new_in_latest && <span className="first-badge">{a.first_in_latest ? "First ever" : "New"}</span>}
        </div>
        <div className="ach-desc">{a.description}</div>
        {a.last ? (
          <div className="ach-last">
            {a.count > 1 ? "Last: " : ""}
            {a.last.char && <>{a.last.char} · </>}
            <GameLink id={a.last.game_id}>{shortDate(a.last.date)} {a.last.result} {a.last.score}</GameLink>
          </div>
        ) : <div className="ach-last muted">Not yet</div>}
      </div>
    </li>
  );
}

function RecordCard({ r, latest }: { r: RecordBook; latest: number | null }) {
  const h = r.holder;
  const prev = r.history.length > 1 ? r.history[r.history.length - 1].prev : null;
  return (
    <li className={`rec${r.set_in_latest ? " fresh" : ""}`}>
      <div className="rec-name">
        {r.name}
        {r.set_in_latest && <span className="first-badge">New</span>}
      </div>
      {h ? (
        <>
          <div className="rec-value">{recordValue(h.value, r.format)}</div>
          <div className="rec-holder">
            {h.char && <><Link to={`/characters/${encodeURIComponent(h.char)}?side=mine`}>{h.char}</Link> · </>}
            <GameLink id={h.game_id}>{shortDate(h.date)} vs {h.opponent}</GameLink>
            {h.game_id === latest && r.scope !== "streak" && <span className="muted"> (latest game)</span>}
          </div>
          {h.detail && <div className="rec-detail">{h.detail}</div>}
          {prev && <div className="rec-detail">Broke {recordValue(prev.value, r.format)}{prev.char ? ` by ${prev.char}` : ""} · {r.history.length} holders so far</div>}
          {r.top.length > 1 && (
            <details className="rec-top">
              <summary>Top {r.top.length}</summary>
              <ol>
                {r.top.map((t, i) => (
                  <li key={i}>
                    <span className="rec-top-v">{recordValue(t.value, r.format)}</span>
                    <span className="rec-top-who">{t.char ?? t.score}</span>
                    <GameLink id={t.game_id}>{shortDate(t.date)}</GameLink>
                  </li>
                ))}
              </ol>
            </details>
          )}
        </>
      ) : <div className="rec-value muted">—</div>}
    </li>
  );
}

export function Trophies() {
  const state = useApi<TrophiesData>("/api/trophies", 30_000);
  const [allStreaks, setAllStreaks] = useState(false);
  return (
    <Async state={state}>
      {(t) => {
        const unlocked = t.achievements.filter((a) => a.count > 0 && a.kind !== "dubious").length;
        const total = t.achievements.filter((a) => a.kind !== "dubious").length;
        const cur = t.streaks.result.current;
        const best = t.streaks.result.best_win;
        const long = longestActive(t.streaks.hitting);
        const record = Math.max(0, ...t.streaks.hitting.map((s) => s.best));
        const streakRows = t.streaks.hitting.filter((s) => s.best > 0)
          .sort((a, b) => b.current - a.current || b.best - a.best);
        const keptStreaks = streakRows.filter((s) => s.current >= MIN_ACTIVE_STREAK || s.best === record);
        const fresh = t.records.filter((r) => r.set_in_latest).length + t.achievements.filter((a) => a.new_in_latest).length;
        return (
          <div className="stack">
            <PageHead
              title="Trophies"
              intro={<>
                {unlocked} of {total} achievements unlocked in {t.games} games.
                {fresh > 0 && t.latest_game_id && <> <Link to={`/games/${t.latest_game_id}`}>{fresh} came from your latest game</Link>.</>}
              </>}
            />

            <div className="tiles">
              <div className="tile">
                <div className="label">Current streak</div>
                <div className="value">{cur ? `${cur.result}${cur.games}` : "—"}</div>
                <div className="sub">{cur ? `since ${shortDate(cur.since.date)}` : "no games yet"}</div>
              </div>
              <div className="tile">
                <div className="label">Best winning streak</div>
                <div className="value">{best?.games ?? "—"}</div>
                <div className="sub">{best ? `${shortDate(best.start.date)} – ${shortDate(best.end.date)}` : "win one to start"}</div>
              </div>
              <div className="tile" title={long ? streakNote(long) : undefined}>
                <div className="label">Longest hitting streak going</div>
                <div className="value">{long?.char ?? "—"}</div>
                <div className="sub">{long ? `${long.current} games${long.current === record ? " · the record" : ""}` : "no one has one going"}</div>
              </div>
              <div className="tile">
                <div className="label">Achievements</div>
                <div className="value">{unlocked}<span className="muted" style={{ fontSize: 18 }}>/{total}</span></div>
                <div className="progress" aria-hidden="true"><i style={{ width: `${(unlocked / total) * 100}%` }} /></div>
              </div>
            </div>

            <section className="panel">
              <div className="panel-head"><h2>Achievements</h2><span className="note">your side only · click a game to relive it</span></div>
              {KINDS.map(({ kind, title, note }) => (
                <div key={kind} className="ach-group">
                  <h3>{title} <span className="muted small">· {note}</span></h3>
                  <ul className="ach-grid">
                    {t.achievements.filter((a) => a.kind === kind)
                      .sort((a, b) => Number(b.count > 0) - Number(a.count > 0))
                      .map((a) => <AchievementCard key={a.key} a={a} />)}
                  </ul>
                </div>
              ))}
            </section>

            <section className="panel">
              <div className="panel-head"><h2>Records book</h2><span className="note">set by your team · ties keep the first holder</span></div>
              {SCOPES.map(({ scope, title }) => (
                <div key={scope} className="ach-group">
                  <h3>{title}</h3>
                  <ul className="rec-grid">
                    {t.records.filter((r) => r.scope === scope).map((r) => <RecordCard key={r.key} r={r} latest={t.latest_game_id} />)}
                  </ul>
                </div>
              ))}
            </section>

            {t.streaks.hitting.length > 0 && (
              <section className="panel">
                <div className="panel-head"><h2>Hitting streaks</h2><span className="note">games in a row with a hit (a game with no at-bat doesn't count) · hot = a streak that long happens under 1 in 10 times at the character's own hit rate</span></div>
                <div className="table-wrap">
                  <table className="stats">
                    <thead><tr><th scope="col">Character</th><th scope="col">Active</th><th scope="col" title="How often a streak this long happens at the character's own hit rate">Odds</th><th scope="col">Best</th><th scope="col">Best ended</th><th scope="col">Games</th></tr></thead>
                    <tbody>
                      {(allStreaks ? streakRows : keptStreaks).map((s) => (
                        <tr key={s.char}>
                          <td><Link to={`/characters/${encodeURIComponent(s.char)}?side=mine`}>{s.char}</Link>{s.hot && <span className="hot-chip" title={streakNote(s)}>hot</span>}</td>
                          <td>{s.current || "—"}</td>
                          <td>{s.current ? oneIn(s.hot_odds) : "—"}</td>
                          <td>{s.best}</td>
                          <td>{s.best_end ? <GameLink id={s.best_end.game_id}>{shortDate(s.best_end.date)}</GameLink> : "—"}</td>
                          <td>{s.games}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {streakRows.length > keptStreaks.length && (
                  <button className="linkish small show-more" aria-expanded={allStreaks} onClick={() => setAllStreaks(!allStreaks)}>
                    {allStreaks ? `Show only streaks of ${MIN_ACTIVE_STREAK}+ and the record` : `Show all ${streakRows.length}`}
                  </button>
                )}
              </section>
            )}
          </div>
        );
      }}
    </Async>
  );
}
