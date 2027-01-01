import type { GameDetail } from "../api";

function stars(n: number | null): string {
  if (n == null) return "—";
  return n > 0 ? "★".repeat(Math.min(5, n)) : "0";
}

/** How tired the arm was, and how many stars each side held at the end of the inning. */
export function Mound({ detail }: { detail: GameDetail }) {
  const { stints, stars: bank } = detail.mound;
  if (!stints.length && !bank.length) return null;
  const innings = (s: { start_inning: number; end_inning: number }) =>
    s.start_inning === s.end_inning ? `${s.start_inning}` : `${s.start_inning}–${s.end_inning}`;
  return (
    <section className="panel" aria-label="Stamina and stars">
      <div className="panel-head">
        <h2>Stamina and stars</h2>
        <span className="note">The arm's stamina across a stint, and each side's stars when the inning ended.</span>
      </div>
      <div className="grid grid-2">
        <div>
          <h3>Pitching stints</h3>
          <ul className="stints">
            {stints.map((s, i) => {
              const you = detail.game.my_side === s.team;
              const start = s.start_stamina ?? 0;
              const end = s.end_stamina ?? 0;
              return (
                <li key={i} className="stint">
                  <div className="stint-top">
                    <span>
                      <span className="team-dot" style={{ background: you ? "var(--you)" : "var(--opp)" }} />
                      <strong>{s.pitcher}</strong>
                      <span className="muted small"> {detail.linescore[s.team].player}{you ? " (you)" : ""}</span>
                    </span>
                    <span className="small muted">Inn {innings(s)} · {s.pitches} pitches · {s.hits} H · {s.runs} R · {s.k} K</span>
                  </div>
                  <div className="stam-row">
                    <span className="small muted">Stamina {s.start_stamina ?? "—"} → {s.end_stamina ?? "—"}</span>
                    <span className="stam" title={`Stamina from ${s.start_stamina ?? "—"} to ${s.end_stamina ?? "—"}`}>
                      <i className="stam-start" style={{ width: `${Math.min(100, start * 10)}%`, background: you ? "var(--you)" : "var(--opp)" }} />
                      <i className="stam-end" style={{ width: `${Math.min(100, end * 10)}%`, background: you ? "var(--you)" : "var(--opp)" }} />
                    </span>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
        <div>
          <h3>Stars at the end of the inning</h3>
          <div className="table-wrap">
            <table className="stats">
              <thead>
                <tr>
                  <th scope="col">Inning</th>
                  <th scope="col">{detail.linescore.away.player}</th>
                  <th scope="col">{detail.linescore.home.player}</th>
                </tr>
              </thead>
              <tbody>
                {bank.map((r) => (
                  <tr key={r.inning}>
                    <td>{r.inning}</td>
                    <StarCell n={r.away} you={detail.game.my_side === "away"} />
                    <StarCell n={r.home} you={detail.game.my_side === "home"} />
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </section>
  );
}

function StarCell({ n, you }: { n: number | null; you: boolean }) {
  return <td className={you ? "star-you" : undefined} title={n == null ? undefined : `${n} star${n === 1 ? "" : "s"}`}>{stars(n)}</td>;
}
