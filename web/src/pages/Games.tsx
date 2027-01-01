import { useEffect, useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi, type GameSummary, type Session } from "../api";
import { PageHead } from "../components/PageHead";
import { EXCITE_TITLE, ExciteMeter } from "../components/ExciteMeter";
import { StatTable, type Column } from "../components/StatTable";
import { Async, settled } from "../components/Status";
import { dateTime } from "../format";

const RESULT = { W: "Win", L: "Loss", T: "Tie" } as const;

const columns: Column<GameSummary>[] = [
  { key: "date", label: "Date", value: (g) => g.date,
    render: (g) => <Link to={`/games/${g.game_id}`} title={g.headline ?? undefined}>{dateTime(g.date)}</Link> },
  { key: "result", label: "Result", value: (g) => g.result, render: (g) => g.result ? (
      <span className={g.result === "W" ? "delta-up" : g.result === "L" ? "delta-down" : ""}>
        {g.result === "W" ? "Win" : g.result === "L" ? "Loss" : "Tie"}
      </span>) : "—" },
  { key: "score", label: "Score", value: (g) => g.my_score != null ? g.my_score - g.opp_score! : null,
    render: (g) => g.my_score != null ? `${g.my_score}–${g.opp_score}` : `${g.away_score}–${g.home_score}` },
  { key: "opponent", label: "Opponent", value: (g) => g.opponent ?? `${g.away_player} / ${g.home_player}` },
  { key: "side", label: "You were", value: (g) => g.my_side ?? "—" },
  { key: "stadium", label: "Stadium", value: (g) => g.stadium },
  { key: "innings", label: "Innings", value: (g) => g.innings_played, render: (g) => `${g.innings_played}/${g.innings_selected}${g.quitter ? " (quit)" : ""}` },
  { key: "excitement", label: "Excitement", title: EXCITE_TITLE,
    value: (g) => g.excitement?.adjusted, render: (g) => g.excitement ? (
      <span className="excite-cell">
        <ExciteMeter level={g.excitement.level} />
        {g.excitement.label} <span className="muted">{g.excitement.adjusted.toFixed(2)}</span>
      </span>) : "—" },
];

const FILTERS = ["vs", "stadium", "since", "until"] as const;

function time(date: string | null) {
  if (!date) return "";
  return new Date(date).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}

/** One game as a one-line board: result, score, the story, where and how exciting. */
function GameRow({ g }: { g: GameSummary }) {
  const score = g.my_score != null ? `${g.my_score}–${g.opp_score}` : `${g.away_score}–${g.home_score}`;
  const who = g.opponent ? `vs ${g.opponent}` : `${g.away_player} at ${g.home_player}`;
  return (
    <li>
      <Link to={`/games/${g.game_id}`} className="grow">
        <span className={`grow-board r-${g.result ?? "none"}`}>
          <span className="grow-result">{g.result ? RESULT[g.result] : "Final"}</span>
          <span className="grow-score">{score}</span>
        </span>
        <span className="grow-main">
          <span className="grow-head">{g.headline ?? `${who} at ${g.stadium}`}</span>
          <span className="grow-meta">
            {who}, {g.stadium}, {time(g.date)}
            {g.innings_played !== g.innings_selected || g.quitter ? `, ${g.innings_played} of ${g.innings_selected} innings` : ""}
            {g.quitter ? " (quit)" : ""}
          </span>
        </span>
        {g.excitement && (
          <span className="grow-excite" title={EXCITE_TITLE}>
            <ExciteMeter level={g.excitement.level} />
            <span>{g.excitement.label}</span>
          </span>
        )}
      </Link>
    </li>
  );
}

export function Games() {
  // Filters live in the URL so a filtered list can be bookmarked or shared.
  const [params, setParams] = useSearchParams();
  const filters = Object.fromEntries(FILTERS.map((k) => [k, params.get(k) ?? ""])) as Record<(typeof FILTERS)[number], string>;
  const view = params.get("view") === "table" ? "table" : "nights";
  const night = params.get("night");
  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
  };
  const set = (key: (typeof FILTERS)[number], value: string) => setParam(key, value);
  const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString();
  const all = useApi<GameSummary[]>("/api/games", 30_000);
  const state = useApi<GameSummary[]>(`/api/games${query ? `?${query}` : ""}`, 30_000);
  const sessions = useApi<Session[]>("/api/sessions", 30_000);
  const opponents = useMemo(() => [...new Set((all.data ?? []).map((g) => g.opponent).filter((o): o is string => !!o))].sort(), [all.data]);
  const stadiums = useMemo(() => [...new Set((all.data ?? []).map((g) => g.stadium))].sort(), [all.data]);
  const nightOf = useMemo(() => {
    const m = new Map<number, Session>();
    for (const s of sessions.data ?? []) for (const g of s.games) m.set(g.game_id, s);
    return m;
  }, [sessions.data]);
  const filtered = Boolean(query);

  // Arriving from a game's "night" link: bring that night into view.
  useEffect(() => {
    if (!night || !state.data || !sessions.data) return;
    document.getElementById(`night-${night}`)?.scrollIntoView({ block: "start" });
  }, [night, state.data, sessions.data]);

  const groups = (games: GameSummary[]) => {
    const out: { key: string; session: Session | undefined; games: GameSummary[] }[] = [];
    for (const g of games) {
      const s = nightOf.get(g.game_id);
      const key = s?.night ?? (g.date ?? "").slice(0, 10);
      const last = out[out.length - 1];
      if (last && last.key === key) last.games.push(g); else out.push({ key, session: s, games: [g] });
    }
    return out;
  };

  return (
    <div className="stack">
      <PageHead
        title="Games"
        intro={<>{import.meta.env.MODE === "pages" ? "Every simulated demo game, newest night first." : "Every game Project Rio has recorded on this Mac, newest night first."} Your record at each park is on the <Link to="/team">Team</Link> page.</>}
        actions={
          <div className="seg" role="group" aria-label="View">
            <button aria-pressed={view === "nights"} onClick={() => setParam("view", "")}>By night</button>
            <button aria-pressed={view === "table"} onClick={() => setParam("view", "table")}>Table</button>
          </div>
        }
      />
      <div className="controls" role="group" aria-label="Filter games">
        <label className="small">Opponent{" "}
          <select value={filters.vs} onChange={(e) => set("vs", e.target.value)}>
            <option value="">Anyone</option>
            {opponents.map((o) => <option key={o}>{o}</option>)}
          </select>
        </label>
        <label className="small">Stadium{" "}
          <select value={filters.stadium} onChange={(e) => set("stadium", e.target.value)}>
            <option value="">All stadiums</option>
            {stadiums.map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label className="small">From{" "}
          <input type="date" value={filters.since} max={filters.until || undefined} onChange={(e) => set("since", e.target.value)} />
        </label>
        <label className="small">To{" "}
          <input type="date" value={filters.until} min={filters.since || undefined} onChange={(e) => set("until", e.target.value)} />
        </label>
        {filtered && <button className="link-button small" onClick={() => setParams(view === "table" ? { view } : {}, { replace: true })}>Clear filters</button>}
        {filtered && state.data && <span className="small muted">{state.data.length} of {all.data?.length ?? "…"} games</span>}
      </div>
      {/* Each night's line waits for the list, so it doesn't move it. */}
      <Async state={settled(sessions) ? state : { ...state, data: null }}>
        {(games) => !games.length ? (
          filtered ? <p className="empty-state">No games match these filters. <button className="link-button" onClick={() => setParams({}, { replace: true })}>Clear them</button> to see every game.</p>
            : <p className="empty-state">No games yet. Finish a game in Project Rio and it will appear here.</p>
        ) : view === "table" ? (
          <section className="panel">
            <StatTable rows={games} columns={columns} initialSort="date" rowKey={(g) => g.game_id} />
          </section>
        ) : (
          <div className="nights">
            {groups(games).map(({ key, session, games: gs }) => (
              <section key={key} id={`night-${key}`} className={`night-group${key === night ? " is-target" : ""}`} aria-label={session?.label ?? key}>
                <header className="night-head">
                  <h2>{session?.label ?? key}</h2>
                  {session && (
                    <span className="night-line">
                      Went {session.W}–{session.L}{session.T ? `–${session.T}` : ""}, runs {session.runs_for}–{session.runs_against}
                      {session.mvp ? <>, MVP <Link to={`/characters/${encodeURIComponent(session.mvp.char)}?side=mine`}>{session.mvp.char}</Link></> : ""}
                    </span>
                  )}
                </header>
                <ol className="grows">{gs.map((g) => <GameRow key={g.game_id} g={g} />)}</ol>
              </section>
            ))}
          </div>
        )}
      </Async>
    </div>
  );
}
