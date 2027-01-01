import { Link, useParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ApiError, fieldingHas, useApi, type CharDetail, type FieldingRow, type PitchingStats } from "../api";
import { PitchingSection } from "../components/Pitching";
import { PitchingAdvanced, PitchingTiles } from "../components/PitchingStats";
import { SprayChart } from "../components/SprayChart";
import { Async } from "../components/Status";
import { WhosePicker } from "../components/Whose";
import { PageHead } from "../components/PageHead";
import { Runs } from "../components/Runs";
import { useWhose } from "../hooks";
import { useState } from "react";
import { MIN_MATCHUP_PA, MIN_OUTS, hasWalks, splitSample } from "../sample";
import { ShowMore } from "../components/ShowMore";
import { ip, num, rate, shortDate, wpa } from "../format";

/** Games at the end of `trend` in the current hitting streak (trophies' rule: a game with no
 *  at-bat neither extends nor breaks it), as the index where it starts and its length. */
function currentStreak(trend: { AB: number; H: number }[]): { from: number; games: number } {
  let from = trend.length, games = 0;
  for (let i = trend.length - 1; i >= 0; i--) {
    if (!trend[i].AB) { if (games) from = i; continue; }
    if (!trend[i].H) break;
    from = i; games += 1;
  }
  return { from, games };
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="tile">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {sub && <div className="sub">{sub}</div>}
    </div>
  );
}

export function Character() {
  const { name = "" } = useParams();
  const [whose, setWhose] = useWhose();
  const state = useApi<CharDetail>(`/api/characters/${encodeURIComponent(name)}?side=${whose}`);
  const staff = useApi<PitchingStats>(`/api/pitching/stats?side=${whose}`);
  const mound = staff.data?.pitchers.find((p) => p.char === name);
  const [allMatchups, setAllMatchups] = useState(false);
  return (
    <div className="stack">
      <PageHead
        crumbs={[{ to: `/characters?side=${whose}`, label: "Characters" }]}
        title={name}
        intro={<>
          {whose === "mine" ? "On your team." : whose === "opp" ? "When playing against you." : "In every game, both sides."}{" "}
          <Link to={`/hitting?side=${whose}&char=${encodeURIComponent(name)}`}>Open {name} in the hitting lab</Link>
        </>}
        actions={<WhosePicker value={whose} onChange={setWhose} />}
      />
      {state.error instanceof ApiError && state.error.status === 404 ? (
        <p className="panel empty-state">
          {name} hasn't {whose === "mine" ? "played on your team" : whose === "opp" ? "played against you" : "appeared in a game"} yet.
        </p>
      ) : (
        <Async state={state}>
          {(c) => {
            const lg = c.league?.batting;
            const trend = c.trend.map((t, i) => ({ ...t, n: i + 1 }));
            // The streak is your side's story (as on the Trophy room); 3 games is where one starts to show.
            const streak = whose === "mine" ? currentStreak(trend) : { from: trend.length, games: 0 };
            const showStreak = streak.games >= 3;
            const splits = c.splits ?? [];
            const allMatch = c.matchups ?? [];
            const { kept: bigMatch, folded: foldedMatch } = splitSample(allMatch, (m) => m.PA >= MIN_MATCHUP_PA);
            const matchups = allMatchups ? allMatch : bigMatch;
            const walks = hasWalks([c.batting]);
            const outs = c.pitching?.outs ?? 0;
            return (
              <>
                <div className="tiles">
                  <Tile label="Games" value={`${c.games}`} sub={`${c.batting.PA} plate appearances`} />
                  <Tile label={walks ? "AVG / OBP / SLG" : "AVG / SLG"} value={`${rate(c.batting.AVG)}`}
                        sub={`${walks ? `${rate(c.batting.OBP)} OBP · ` : ""}${rate(c.batting.SLG)} SLG`} />
                  <Tile label="wOBA" value={rate(c.batting.wOBA)} sub={lg ? `community ${rate(lg.wOBA)}` : "no community baseline yet"} />
                  <Tile label="wRC+" value={c.batting.wRC_plus == null ? "—" : `${Math.round(c.batting.wRC_plus)}`}
                        sub={`${c.regressed.wRC_plus == null ? "—" : Math.round(c.regressed.wRC_plus)} regressed · park factor ${c.park_factor.toFixed(2)}`} />
                  <Tile label="xBA / xSLG" value={rate(c.batting.xBA ?? null)} sub={`${rate(c.batting.xSLG ?? null)} xSLG · from contact quality`} />
                  <Tile label="Home runs" value={`${c.batting.HR}`} sub={`${c.batting.K} strikeouts`} />
                  <Tile label="WPA" value={wpa(c.wpa.batting)}
                        sub={c.pitching && c.pitching.outs > 0 ? `at the plate · ${wpa(c.wpa.pitching)} pitching` : "win probability added at the plate"} />
                  {c.pitching && c.pitching.outs > 0 && (
                    <Tile label="Pitching" value={num(c.pitching.ERA)} sub={`ERA over ${ip(c.pitching.outs)} IP · FIP ${num(c.pitching.FIP)}`} />
                  )}
                </div>
                <div className="grid grid-2">
                  <section className="panel">
                    <div className="panel-head"><h2>Hits by game</h2><span className="note">oldest to newest
                      {showStreak && <> · <span className="streak-key" aria-hidden="true" /> current hitting streak, {streak.games} games</>}</span></div>
                    <ResponsiveContainer width="100%" height={220}>
                      <BarChart data={trend} margin={{ top: 8, right: 8, bottom: 0, left: -20 }}>
                        <CartesianGrid vertical={false} stroke="var(--line)" />
                        <XAxis dataKey="n" tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={{ stroke: "var(--line-strong)" }} tickLine={false} />
                        <YAxis allowDecimals={false} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
                        <Tooltip
                          cursor={{ fill: "var(--line)", opacity: 0.5 }}
                          content={({ active, payload }) => {
                            if (!active || !payload?.length) return null;
                            const d = payload[0].payload as (typeof trend)[number];
                            return (
                              <div className="chart-tip">
                                <div className="tip-title">{shortDate(d.date)}: {d.H} for {d.AB}</div>
                                {d.HR ? `${d.HR} HR · ` : ""}{d.K} K · wOBA {rate(d.wOBA)}
                              </div>
                            );
                          }}
                        />
                        <Bar dataKey="H" fill="var(--you)" radius={[4, 4, 0, 0]} isAnimationActive={false}>
                          {trend.map((t, i) => <Cell key={t.n} fill={showStreak && i >= streak.from ? "var(--gold)" : "var(--you)"} />)}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </section>
                  <section className="panel">
                    <div className="panel-head"><h2>Where the ball went</h2><span className="note">{c.contacts.length} balls in play</span></div>
                    <SprayChart points={c.contacts} />
                  </section>
                </div>
                {(c.fielding?.length ?? 0) > 0 && <FieldingPanel rows={c.fielding!} name={c.char} whose={whose} />}
                {(splits.length > 0 || matchups.length > 0) && (
                  <div className="grid grid-2">
                    {splits.length > 0 && (
                      <section className="panel">
                        <div className="panel-head">
                          <h2>Situational splits</h2>
                          <span className="note">clutch, runners & Mario mechanics</span>
                        </div>
                        <div className="table-wrap">
                          <table className="stats">
                            <thead>
                              <tr>
                                <th scope="col">Situation</th>
                                <th scope="col">PA</th>
                                <th scope="col">H</th>
                                <th scope="col">XBH</th>
                                <th scope="col">HR</th>
                                <th scope="col">RBI</th>
                                <th scope="col">AVG</th>
                                <th scope="col">OPS</th>
                              </tr>
                            </thead>
                            <tbody>
                              {splits.map((s) => (
                                <tr key={s.situation}>
                                  <td>{s.situation}</td>
                                  <td>{s.PA}</td>
                                  <td>{s.H}</td>
                                  <td>{s.XBH}</td>
                                  <td>{s.HR}</td>
                                  <td>{s.RBI}</td>
                                  <td>{rate(s.AVG)}</td>
                                  <td>{rate(s.OPS)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </section>
                    )}
                    {allMatch.length > 0 && (
                      <section className="panel">
                        <div className="panel-head">
                          <h2>Pitcher matchups</h2>
                          <span className="note">head-to-head results at the plate{foldedMatch && !allMatchups ? ` · ${MIN_MATCHUP_PA}+ PA` : ""}</span>
                        </div>
                        <div className="table-wrap">
                          <table className="stats">
                            <thead>
                              <tr>
                                <th scope="col">vs Pitcher</th>
                                <th scope="col">PA</th>
                                <th scope="col">H</th>
                                <th scope="col">HR</th>
                                <th scope="col">K</th>
                                <th scope="col">AVG</th>
                                <th scope="col">OPS</th>
                              </tr>
                            </thead>
                            <tbody>
                              {matchups.map((m) => (
                                <tr key={m.pitcher}>
                                  <td><Link to={`/characters/${encodeURIComponent(m.pitcher)}`}>{m.pitcher}</Link></td>
                                  <td>{m.PA}</td>
                                  <td>{m.H}</td>
                                  <td>{m.HR}</td>
                                  <td>{m.K}</td>
                                  <td>{rate(m.AVG)}</td>
                                  <td>{rate(m.OPS)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        {matchups.length === 0 && <p className="small muted">No pitcher has faced {name} {MIN_MATCHUP_PA} times yet.</p>}
                        <ShowMore folded={foldedMatch} open={allMatchups} onToggle={() => setAllMatchups(!allMatchups)} under={`${MIN_MATCHUP_PA} PA`} />
                      </section>
                    )}
                  </div>
                )}
                {outs > 0 && outs < MIN_OUTS && (
                  <p className="small muted">
                    {name} has pitched {ip(outs)} inning{outs === 3 ? "" : "s"}, not enough to break down; the breakdown starts at {MIN_OUTS / 3}.{" "}
                    <Link to={`/pitching?side=${whose === "opp" ? "opp" : "mine"}&char=${encodeURIComponent(name)}`}>See the line next to the rest of the staff</Link>.
                  </p>
                )}
                {mound && outs >= MIN_OUTS && (
                  <section className="panel">
                    <div className="panel-head">
                      <h2>Pitching overall</h2>
                      <span className="note"><Link to={`/pitching?side=${whose === "opp" ? "opp" : "mine"}&char=${encodeURIComponent(name)}`}>
                        next to the rest of the staff</Link></span>
                    </div>
                    <PitchingTiles s={mound} />
                    <PitchingAdvanced s={mound} />
                  </section>
                )}
                {c.pitching && c.pitching.pitches > 0 && outs >= MIN_OUTS && (
                  <PitchingSection key={`${name}-${whose}`} fixed title={`${name} on the mound`}
                                   query={`side=${whose}&char=${encodeURIComponent(name)}`} />
                )}
              </>
            );
          }}
        </Async>
      )}
    </div>
  );
}

/** One row per position: this character's defense in your games next to the community's. */
function FieldingPanel({ rows, name, whose }: { rows: FieldingRow[]; name: string; whose: string }) {
  const sorted = [...rows].sort((a, b) => b.batters - a.batters);
  // Arm, DP and community columns need tables `rio baselines` builds: no column until there's something in it.
  const has = fieldingHas(rows, rows.some((r) => r.community != null));
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Fielding</h2>
        <span className="note">runs above an average fielder · per 100 batters at the position · <Link to={`/fielding?side=${whose}`}>compare everyone</Link></span>
      </div>
      <div className="table-wrap">
        <table className="stats">
          <thead>
            <tr>
              <th scope="col">Pos</th>
              <th scope="col" title="Batters faced while playing this position">Batters</th>
              <th scope="col" title="Balls in play this fielder reached first">Balls</th>
              <th scope="col">Hits saved</th>
              <th scope="col">Range</th>
              {has.arm && <th scope="col">Arm</th>}
              {has.dp && <th scope="col">DP</th>}
              <th scope="col">Runs</th>
              <th scope="col" title="Per 100 batters, your games">Yours</th>
              {has.community && <th scope="col" title={`${name} at this position in community games, per 100 batters (regressed)`}>Community</th>}
              <th scope="col" title="Yours pulled toward the community until a few hundred batters">Best guess</th>
              <th scope="col" title="Errors (input + chemistry)">E</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((r) => (
              <tr key={r.pos}>
                <td>{r.pos}</td>
                <td>{r.batters}</td>
                <td>{r.balls}</td>
                <td><Runs v={r.hits_saved} /></td>
                <td><Runs v={r.range_runs} /></td>
                {has.arm && <td title={`${r.kills} thrown out in ${r.arm_chances} chances`}>{r.arm_chances ? <Runs v={r.arm_runs} /> : <span className="muted">·</span>}</td>}
                {has.dp && <td title={`${r.dps} turned of ${r.dp_chances}`}>{r.dp_chances ? <Runs v={r.dp_runs} /> : <span className="muted">·</span>}</td>}
                <td><Runs v={r.runs} /></td>
                <td><Runs v={r.per100} digits={2} /></td>
                {has.community && <td><Runs v={r.community?.regressed.per100} digits={2} /></td>}
                <td><b><Runs v={r.regressed.per100} digits={2} /></b></td>
                <td title={`${r.input} input · ${r.chem} chemistry · ${r.misplays} misplays`}>{r.errors}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
