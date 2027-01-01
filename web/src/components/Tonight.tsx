import { useState } from "react";
import { Link } from "react-router-dom";
import { nightOf, type Session, type SessionPerformer, type Trophies } from "../api";
import { ip, recordValue, wpa } from "../format";
import { EXCITE_TITLE } from "./ExciteMeter";
import { Medal } from "./Medal";

/** Feats named under "Unlocked tonight" before "+N more". */
const TOP_FEATS = 3;

function performerLine(p: SessionPerformer): string {
  const parts: string[] = [];
  if (p.PA) {
    parts.push(`${p.H}-for-${p.AB}`);
    if (p.HR) parts.push(p.HR === 1 ? "HR" : `${p.HR} HR`);
    if (p.RBI) parts.push(`${p.RBI} RBI`);
  }
  if (p.outs) parts.push(`${ip(p.outs)} IP, ${p.ER} ER, ${p.pK} K`);
  return parts.join(", ");
}

/** The latest night of play: record, every game's headline, the MVP, and what got unlocked. */
export function Tonight({ session, trophies }: { session: Session; trophies: Trophies | null }) {
  const live = session.night === nightOf(new Date());
  const games = [...session.games].reverse(); // newest first
  const feats = Object.values(
    session.feats.reduce<Record<string, { key: string; n: number; chars: string[] }>>((acc, f) => {
      const a = (acc[f.key] ??= { key: f.key, n: 0, chars: [] });
      a.n += 1;
      if (f.char && !a.chars.includes(f.char)) a.chars.push(f.char);
      return acc;
    }, {}),
  );
  const names = Object.fromEntries((trophies?.achievements ?? []).map((a) => [a.key, a]));
  // The rarest first (fewest times earned ever), as words; the rest wait behind "+N more".
  feats.sort((a, b) => (names[a.key]?.count ?? 0) - (names[b.key]?.count ?? 0));
  const [allFeats, setAllFeats] = useState(false);
  const shownFeats = allFeats ? feats : feats.slice(0, TOP_FEATS);
  const diff = session.runs_for - session.runs_against;
  return (
    <section className="panel tonight" aria-label={live ? "Tonight" : "Last session"}>
      <div className="panel-head">
        <h2>{live ? <><span className="live-dot" aria-hidden="true" />Tonight</> : `Last session · ${session.label}`}</h2>
        <span className="note">
          {session.games.length} game{session.games.length === 1 ? "" : "s"} · {session.runs_for}–{session.runs_against} runs
          {diff ? ` (${diff > 0 ? "+" : ""}${diff})` : ""}
        </span>
      </div>
      <div className="tonight-grid">
        <div>
          <div className="tonight-record">
            {session.W}–{session.L}{session.T ? `–${session.T}` : ""}
            <span className="dots" aria-hidden="true">
              {session.games.map((g) => <i key={g.game_id} className={`dot-${g.result}`} />)}
            </span>
          </div>
          <ol className="tonight-games">
            {games.map((g) => (
              <li key={g.game_id}>
                <span className={`res res-${g.result}`}>{g.result}</span>
                <span className="tg-score">{g.my_score}–{g.opp_score}</span>
                <Link to={`/games/${g.game_id}`} className="tg-head">{g.headline}</Link>
                <span className="tg-excite muted" title={`${g.excitement.adjusted.toFixed(2)}. ${EXCITE_TITLE}`}>{g.excitement.label}</span>
              </li>
            ))}
          </ol>
          {session.performers.length > 0 && (
            <div className="table-wrap" style={{ marginTop: 12 }}>
              <table className="stats">
                <thead>
                  <tr><th scope="col">Top performers</th><th scope="col">G</th><th scope="col">H-AB</th><th scope="col">HR</th>
                    <th scope="col">RBI</th><th scope="col">Pitching</th><th scope="col">WPA</th></tr>
                </thead>
                <tbody>
                  {session.performers.map((p) => (
                    <tr key={p.char}>
                      <td><Link to={`/characters/${encodeURIComponent(p.char)}?side=mine`}>{p.char}</Link></td>
                      <td>{p.G}</td><td>{p.H}-{p.AB}</td><td>{p.HR}</td><td>{p.RBI}</td>
                      <td>{p.outs ? `${ip(p.outs)} IP, ${p.ER} ER, ${p.pK} K` : "—"}</td>
                      <td className={p.wpa >= 0 ? "delta-up" : "delta-down"}>{wpa(p.wpa)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        <div className="tonight-side">
          {session.mvp && session.mvp.wpa > 0 && (
            <div className="mvp">
              <div className="star-label">{live ? "MVP so far" : "Session MVP"}</div>
              <div className="star-name"><Link to={`/characters/${encodeURIComponent(session.mvp.char)}?side=mine`}>{session.mvp.char}</Link></div>
              <div className="star-line">{performerLine(session.mvp)}</div>
              <div className="small delta-up">{wpa(session.mvp.wpa)} WPA over {session.mvp.G} game{session.mvp.G === 1 ? "" : "s"}</div>
            </div>
          )}
          {(feats.length > 0 || session.records.length > 0) && (
            <div className="tonight-unlocks">
              <h3>Unlocked {live ? "tonight" : "that night"}</h3>
              <ul className="feat-list">
                {shownFeats.map((f) => (
                  <li key={f.key} title={names[f.key]?.description}>
                    <Medal code={f.key} kind={names[f.key]?.kind} size={26} />
                    <span>
                      <strong>{names[f.key]?.name ?? f.key}</strong>{f.n > 1 && <> ×{f.n}</>}
                      {f.chars.length > 0 && <span className="muted"> · {f.chars.join(", ")}</span>}
                    </span>
                  </li>
                ))}
              </ul>
              {feats.length > TOP_FEATS && (
                <button className="linkish small" aria-expanded={allFeats} onClick={() => setAllFeats(!allFeats)}>
                  {allFeats ? "Show fewer" : `+${feats.length - TOP_FEATS} more`}
                </button>
              )}
              {session.records.length > 0 && (
                <ul className="tonight-records">
                  {session.records.map((r) => (
                    <li key={r.key}>
                      <span className="record-icon small-icon" aria-hidden="true">#1</span>
                      <span><strong>{r.name}</strong> <span className="muted">{r.char ? `${r.char}, ` : ""}{recordValue(r.value, r.format)}</span></span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
