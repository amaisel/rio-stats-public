import { Link } from "react-router-dom";
import { useApi, type ParkTour as Tour, type TeamResults, type TeamStats, type WLT } from "../api";
import { PageHead } from "../components/PageHead";
import { ParkTour } from "../components/ParkTour";
import { PitchingTiles } from "../components/PitchingStats";
import { Async } from "../components/Status";
import { hasWalks } from "../sample";
import { WhosePicker } from "../components/Whose";
import { num, pct, rate, runs, signed, wpa } from "../format";
import { useLastLoaded, useWhose } from "../hooks";

/** Your side as one team over every game, or the side you played against: totals only.
 *  How the games went, runs by inning, the lineup as one hitter, the staff as one
 *  pitcher, the fielders as one glove and wins added. One row per character lives on
 *  Hitting, Pitching and Fielding; each character as a whole on Characters. */
export function Team() {
  const [whose, setWhose] = useWhose();
  const side = whose === "opp" ? "opp" : "mine";
  const team = useLastLoaded(useApi<TeamStats>(`/api/team?side=${side}`));
  const tour = useApi<Tour>(side === "mine" ? "/api/parks" : null);
  const q = `?side=${side}`;
  return (
    <div className="stack">
      <PageHead
        title="Team"
        intro={side === "mine" ? "Your team over every game, as one team: how the games went, and the lineup, staff and fielders as a whole."
          : "Your opponents over every game, as one team."}
        actions={
          <WhosePicker value={side} onChange={setWhose} only={["mine", "opp"]} />
        }
        about={<>
          <p>Counting stats come from the box score of every game. wOBA and wRC+ are measured against every plate
            appearance in your games, both teams, with games against the CPU and against people kept apart; wRC+ is
            park-adjusted and 100 is average. xBA is what the community's batters get on balls struck the same way.</p>
          <p>ERA- and FIP- put the staff against the same league: 100 is average, lower is better. Fielding runs are
            runs saved against an average fielder on the same balls. Wins added sums the change in win probability over
            every play, split by who made it.</p>
          <p>The expected record is Pythagorean: runs scored<sup>1.83</sup> ÷ (scored<sup>1.83</sup> + allowed<sup>1.83</sup>).
            Runs by inning are per half-inning batted, so later innings, which only longer games reach, aren't
            undercounted; innings past a game's set length are Extras.</p>
        </>}
      />
      <Async state={team}>
        {(t) => {
          const r = t.record;
          const b = t.batting;
          const f = t.fielding;
          const res = t.results;
          const diff = r.RS - r.RA;
          return (
            <>
              <div className="tiles" aria-label="Record">
                <div className="tile"><div className="label">Record</div><div className="value">{wl(r)}</div>
                  <div className="sub">{r.G} games · {pct(r.G ? r.W / r.G : null)} wins</div></div>
                <div className="tile"><div className="label">Expected record</div>
                  <div className="value">{res.pythag.W == null ? "—" : `${Math.round(res.pythag.W)}–${r.G - Math.round(res.pythag.W)}`}</div>
                  <div className="sub">from runs scored and allowed</div></div>
                <div className="tile"><div className="label">Runs per game</div><div className="value">{num(r.RS_per_game, 1)}</div>
                  <div className="sub">{r.RS} scored · {res.shutouts.against} time{res.shutouts.against === 1 ? "" : "s"} shut out</div></div>
                <div className="tile"><div className="label">Allowed per game</div><div className="value">{num(r.RA_per_game, 1)}</div>
                  <div className="sub">{r.RA} allowed · {res.shutouts.for} shutout{res.shutouts.for === 1 ? "" : "s"}</div></div>
                <div className="tile"><div className="label">Run differential</div>
                  <div className={`value ${diff > 0 ? "delta-up" : diff < 0 ? "delta-down" : ""}`}>{signed(diff)}</div>
                  <div className="sub">{signed(Number((diff / (r.G || 1)).toFixed(1)))} a game · {r.innings} innings</div></div>
              </div>

              <div className="grid grid-2">
                <section className="panel">
                  <div className="panel-head"><h2>How the games went</h2><span className="note">record in each kind of game</span></div>
                  <Splits res={res} />
                </section>
                <section className="panel">
                  <div className="panel-head"><h2>Runs by inning</h2><span className="note">per half-inning batted</span></div>
                  <ByInning res={res} side={side} />
                </section>
              </div>

              <section className="panel">
                <div className="panel-head"><h2>Batting</h2>
                  <span className="note"><Link to={`/hitting${q}`}>Each hitter, contact and launch on Hitting</Link></span></div>
                <div className="tiles">
                  <div className="tile"><div className="label">AVG</div><div className="value">{rate(b.AVG)}</div>
                    <div className="sub">{hasWalks([b]) ? `OBP ${rate(b.OBP)} · ` : ""}SLG {rate(b.SLG)} · xBA {rate(b.xBA ?? null)}</div></div>
                  <div className="tile"><div className="label">wOBA</div><div className="value">{rate(b.wOBA)}</div>
                    <div className="sub">league {rate(t.lg.wOBA)}</div></div>
                  <div className="tile"><div className="label">wRC+</div><div className="value">{b.wRC_plus == null ? "—" : Math.round(b.wRC_plus)}</div>
                    <div className="sub">100 = average</div></div>
                  <div className="tile"><div className="label">AB / HR</div><div className="value">{num(b.AB_HR ?? null, 1)}</div>
                    <div className="sub">{b.HR} HR · ISO {rate(b.ISO)}</div></div>
                  <div className="tile"><div className="label">Strikeouts</div><div className="value">{pct(b.K_pct)}</div>
                    <div className="sub">BABIP {rate(b.BABIP)}</div></div>
                </div>
              </section>

              <section className="panel">
                <div className="panel-head"><h2>Pitching</h2>
                  <span className="note"><Link to={`/pitching${q}`}>Each pitcher, the advanced line and the arsenal on Pitching</Link></span></div>
                <PitchingTiles s={t.pitching.team} />
              </section>

              <div className="grid grid-2">
                <section className="panel">
                  <div className="panel-head"><h2>Fielding</h2>
                    <span className="note"><Link to={`/fielding${q}`}>By character and position</Link></span></div>
                  <div className="tiles">
                    <div className="tile"><div className="label">Fielding runs</div><div className="value">{runs(f.runs)}</div>
                      <div className="sub">{f.balls} balls played</div></div>
                    <div className="tile"><div className="label">Errors</div><div className="value">{f.errors}</div>
                      <div className="sub">{f.misplays} misplay{f.misplays === 1 ? "" : "s"}</div></div>
                    <div className="tile"><div className="label">Double plays</div><div className="value">{f.dps}</div>
                      <div className="sub">{f.kills} outfield assist{f.kills === 1 ? "" : "s"}</div></div>
                  </div>
                </section>
                <section className="panel">
                  <div className="panel-head"><h2>Wins added</h2><span className="note">win probability, summed over every play</span></div>
                  <div className="tiles">
                    <WpaTile label="Batting" v={t.wpa.batting} />
                    <WpaTile label="Pitching" v={t.wpa.pitching} />
                    <WpaTile label="Baserunning" v={t.wpa.baserunning} />
                  </div>
                </section>
              </div>

              {tour.data && <ParkTour tour={tour.data} />}
            </>
          );
        }}
      </Async>
    </div>
  );
}

function wl(r: WLT) {
  return `${r.W}–${r.L}${r.T ? `–${r.T}` : ""}`;
}

function WpaTile({ label, v }: { label: string; v: number }) {
  return (
    <div className="tile"><div className="label">{label}</div>
      <div className={`value ${v > 0 ? "delta-up" : v < 0 ? "delta-down" : ""}`}>{wpa(v)}</div>
      <div className="sub">wins</div></div>
  );
}

/** W–L in each kind of game, with the win rate as a bar against .500. */
function Splits({ res }: { res: TeamResults }) {
  return (
    <table className="stats splits-table">
      <thead><tr><th>Games</th><th>G</th><th>W–L</th><th>Win %</th></tr></thead>
      <tbody>
        {res.splits.map((s) => {
          const p = s.G ? (s.W + s.T / 2) / s.G : null;
          return (
            <tr key={s.key}>
              <td>{s.label}</td>
              <td>{s.G}</td>
              <td>{s.G ? wl(s) : "—"}</td>
              <td className="split-pct">
                {p == null ? "—" : <><span className="split-bar" aria-hidden="true" style={{ ["--p" as string]: `${p * 100}%` }} />{rate(p)}</>}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** Scored and allowed per half-inning, inning by inning, as paired bars. */
function ByInning({ res, side }: { res: TeamResults; side: "mine" | "opp" }) {
  const rows = res.by_inning;
  const max = Math.max(1, ...rows.flatMap((r) => [r.RS_per ?? 0, r.RA_per ?? 0]));
  const [us, them] = side === "mine" ? ["you", "opp"] : ["opp", "you"];
  return (
    <>
      <div className="by-inning" role="table" aria-label="Runs per half-inning, by inning">
        {rows.map((r) => (
          <div key={r.inning} className="by-inning-row" role="row"
               title={`${r.inning === "Extras" ? "Extra innings" : `Inning ${r.inning}`}: ${r.RS} scored, ${r.RA} allowed over ${r.halves} half-innings batted`}>
            <span className="by-inning-k" role="rowheader">{r.inning === "Extras" ? "X" : r.inning}</span>
            <span className="by-inning-bars" role="cell">
              <span className={`bar bar-${us}`} style={{ width: `${((r.RS_per ?? 0) / max) * 100}%` }} />
              <span className={`bar bar-${them}`} style={{ width: `${((r.RA_per ?? 0) / max) * 100}%` }} />
            </span>
            <span className="by-inning-v" role="cell">{num(r.RS_per, 2)}<br /><span className="muted">{num(r.RA_per, 2)}</span></span>
          </div>
        ))}
      </div>
      <div className="legend small">
        <span><i className={`swatch bar-${us}`} /> scored</span>
        <span><i className={`swatch bar-${them}`} /> allowed</span>
        <span className="muted">· X = extra innings</span>
      </div>
    </>
  );
}
