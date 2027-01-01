import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi, type Baselines, type CharSummary, type Hitting as HittingData, type Rates, type TeamStats } from "../api";
import { BallFlight } from "../components/BallFlight";
import { BatContact } from "../components/BatContact";
import { LaunchFan, bandLabel } from "../components/LaunchFan";
import { OutcomeBars } from "../components/OutcomeBars";
import { PitchMix } from "../components/PitchMix";
import { LegendShapes, Marker, OUTCOME_GROUPS, SprayChart, groupOf } from "../components/SprayChart";
import { StatTable, type Column } from "../components/StatTable";
import { Async, settled } from "../components/Status";
import { ShowMore } from "../components/ShowMore";
import { ColumnsToggle } from "../components/ColumnsToggle";
import { MIN_PA, hasWalks, splitSample } from "../sample";
import { WhosePicker } from "../components/Whose";
import { feet, num, pct, rate, signed, wpa } from "../format";
import { useLastLoaded, useWhose } from "../hooks";
import { PageHead } from "../components/PageHead";
import { Findings } from "../components/Findings";

const SWING_NAME: Record<string, string> = { None: "Bunt" };
const TYPE_NAME = { "ground ball": "Ground ball", "line drive": "Line drive", "fly ball": "Fly ball", "pop-up": "Pop-up" };
/** Arcs the ball-flight chart draws for the whole side before "Every ball": the longest. */
const FLIGHT_TOP = 50;
/** The name the totals row goes by. */
const TOTAL = "All";

/** One hitter: the box-score line (`s`, from /api/characters) and the balls they put in
 *  play (`r`, the lab's contact rates). The totals row is the side's. */
type HitterRow = { char: string; s: CharSummary; r: Rates | null };

function vsCommunity(mine: number | null, league: number | null | undefined) {
  if (mine == null || league == null) return <span className="muted">—</span>;
  const diff = mine - league;
  return <span className={diff > 0 ? "delta-up" : "delta-down"}>{diff > 0 ? "+" : "−"}{rate(Math.abs(diff))}</span>;
}

/** The side as one hitter, for the table's totals row. */
function totalRow(t: TeamStats, overall: Rates): HitterRow {
  return { char: TOTAL, r: overall, s: {
    char: TOTAL, games: t.record.G, batting: t.batting, wOBA_regressed: t.regressed.wOBA, regressed: t.regressed, lg: t.lg,
    park_factor: t.park_factor, pitching: null, wpa: t.wpa, league: null, fielding_runs: t.fielding_runs,
  } as CharSummary };
}

/** Columns shown under "Key stats": results, power and how the contact compares. */
const MAIN_COLS = new Set(["char", "PA", "AVG", "SLG", "HR", "abhr", "wrc", "wpa", "vs"]);

export function Hitting() {
  // Side and character live in the URL, so a character page can link straight here.
  const [whose, setWhoseParam] = useWhose();
  const [params, setParams] = useSearchParams();
  const char = params.get("char") ?? "";
  const setChar = (c: string) => {
    const next = new URLSearchParams(params);
    if (c) next.set("char", c); else next.delete("char");
    setParams(next, { replace: true });
  };
  const [groups, setGroups] = useState<Set<string>>(new Set(OUTCOME_GROUPS.map((g) => g.key)));
  const [allChars, setAllChars] = useState(false);
  // A whole side's 900 balls overplot both charts, so they start on the hits and the longest
  // flights; one character's balls are few enough to draw them all.
  const [everyBall, setEveryBall] = useState(false);
  // The whole side feeds the table and the dropdown; picking a character adds one request.
  const all = useApi<HittingData>(`/api/hitting?side=${whose}`);
  const picked = useApi<HittingData>(char ? `/api/hitting?side=${whose}&char=${encodeURIComponent(char)}` : null);
  const page = useLastLoaded(char ? picked : all);
  const byChar = useLastLoaded(all).data?.by_char ?? [];
  // The hitters table's box-score half and its totals row; the batting findings too.
  const people = useLastLoaded(useApi<CharSummary[]>(`/api/characters?side=${whose}`));
  const team = useLastLoaded(useApi<TeamStats>(`/api/team?side=${whose}`));
  const base = useApi<Baselines>("/api/baselines");
  const [wide, setWide] = useState(false);
  const chars = useMemo(() => (people.data ?? []).filter((c) => c.batting.PA > 0).map((c) => c.char).sort(), [people.data]);

  const toggle = (key: string) => setGroups((prev) => {
    const next = new Set(prev);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });

  const nameCell = (r: HitterRow) => r.char === TOTAL ? <strong>All</strong> : (
    <button className={`linkish${r.char === char ? " on" : ""}`} aria-pressed={r.char === char}
            onClick={() => setChar(r.char === char ? "" : r.char)}>{r.char}</button>
  );
  const walks = hasWalks((people.data ?? []).map((c) => c.batting));
  const columns: Column<HitterRow>[] = [
    { key: "char", label: "Character", value: (r) => r.char, render: nameCell },
    { key: "games", label: "G", value: (r) => r.s.games },
    { key: "PA", label: "PA", value: (r) => r.s.batting.PA },
    { key: "H", label: "H", value: (r) => r.s.batting.H },
    { key: "AVG", label: "AVG", value: (r) => r.s.batting.AVG, render: (r) => rate(r.s.batting.AVG) },
    ...(walks ? [{ key: "OBP", label: "OBP", value: (r: HitterRow) => r.s.batting.OBP, render: (r: HitterRow) => rate(r.s.batting.OBP) }] : []),
    { key: "SLG", label: "SLG", value: (r) => r.s.batting.SLG, render: (r) => rate(r.s.batting.SLG) },
    { key: "HR", label: "HR", value: (r) => r.s.batting.HR },
    { key: "abhr", label: "AB/HR", title: "At-bats per home run: lower means more power (— without a homer)", lowFirst: true, value: (r) => r.s.batting.AB_HR ?? null, render: (r) => num(r.s.batting.AB_HR ?? null, 1) },
    { key: "wOBA", label: "wOBA", title: "Weighted on-base average: run values from the community pool, scaled so the league in your games has wOBA = OBP", value: (r) => r.s.batting.wOBA, render: (r) => rate(r.s.batting.wOBA) },
    { key: "wrc", label: "wRC+", title: "Runs created vs. the league in your games (you and your opponent; games against the CPU and against people kept apart), park-adjusted; 100 = average", value: (r) => r.s.batting.wRC_plus, render: (r) => r.s.batting.wRC_plus == null ? "—" : Math.round(r.s.batting.wRC_plus) },
    { key: "wrcreg", label: "wRC+ (reg.)", title: "wRC+ regressed toward 100 until ~100 PA", value: (r) => r.s.regressed.wRC_plus, render: (r) => r.s.regressed.wRC_plus == null ? "—" : Math.round(r.s.regressed.wRC_plus) },
    { key: "wpa", label: "WPA", title: "Win probability added at the plate, summed over games (+0.10 = one tenth of a win)", value: (r) => r.s.wpa.batting, render: (r) => wpa(r.s.wpa.batting) },
    { key: "K", label: "K %", value: (r) => r.s.batting.K_pct, render: (r) => pct(r.s.batting.K_pct) },
    { key: "xBA", label: "xBA", title: "Expected AVG from contact type, power and launch angle (community rates); strikeouts count as outs", value: (r) => r.s.batting.xBA ?? null, render: (r) => rate(r.s.batting.xBA ?? null) },
    { key: "lg", label: "vs community", title: "This wOBA minus the character's wOBA in community games (online, people vs people)", value: (r) => r.s.batting.wOBA != null && r.s.league?.batting.wOBA != null ? r.s.batting.wOBA - r.s.league.batting.wOBA : null,
      render: (r) => vsCommunity(r.s.batting.wOBA, r.s.league?.batting.wOBA) },
    { key: "n", label: "Balls", title: "Balls put in play that ended a plate appearance", value: (r) => r.r?.n ?? 0 },
    { key: "hit_rate", label: "Hit %", title: "Hits per ball in play", value: (r) => r.r?.hit_rate ?? null, render: (r) => pct(r.r?.hit_rate) },
    { key: "xbh_rate", label: "XBH %", title: "Extra-base hits per ball in play", value: (r) => r.r?.xbh_rate ?? null, render: (r) => pct(r.r?.xbh_rate) },
    { key: "power", label: "Power", title: "Average ball power", value: (r) => r.r?.avg_power ?? null, render: (r) => (r.r?.avg_power != null ? Math.round(r.r.avg_power) : "—") },
    { key: "xba", label: "Contact odds", title: "Community hit rate for balls struck like these (contact, power, launch angle). It doesn't know where they landed or who fielded them.", value: (r) => r.r?.xba ?? null, render: (r) => rate(r.r?.xba) },
    { key: "vs", label: "vs contact", title: "Hits above or below what the contact odds expect. Not luck: where the balls landed and who fielded them aren't counted.", value: (r) => r.r?.vs_odds ?? null,
      render: (r) => { const v = r.r?.vs_odds; return <span className={(v ?? 0) >= 0.5 ? "delta-up" : (v ?? 0) <= -0.5 ? "delta-down" : ""}>{v == null ? "—" : signed(Math.round(v))}</span>; } },
  ];
  const rates = new Map(byChar.map((r) => [r.char, r]));
  const hitters: HitterRow[] = (people.data ?? []).filter((c) => c.batting.PA > 0)
    .map((c) => ({ char: c.char, s: c, r: rates.get(c.char) ?? null }));
  const { kept, folded } = splitSample(hitters, (h) => h.s.batting.PA >= MIN_PA || h.char === char);
  const overall = useLastLoaded(all).data?.overall;
  const footer = team.data && overall ? totalRow(team.data, overall) : undefined;
  const pool = base.data?.pool;
  // Everything on the page waits for all three, so no panel arrives and pushes another down.
  const ready = settled(people, team) ? page : { ...page, data: null };

  return (
    <div className="stack" aria-busy={page.loading}>
      <PageHead
        title="Hitting"
        intro="Every hitter, one row each, and every ball put in play: what made it a hit, and who's squaring it up."
        actions={<WhosePicker value={whose} onChange={(w) => setWhoseParam(w)} />}
        about={<>
          <p>The hitters table is the box score: wOBA and wRC+ are measured against every plate appearance in your games,
            both teams, with games against the CPU and against people kept apart; wRC+ is park-adjusted and 100 is
            average. {pool ? `"vs community" compares each character with itself across ${pool.games.toLocaleString()} community games (${pool.label}), online games between people, which score less than games against the CPU.`
              : "Community comparisons appear after the first community sync."}</p>
          <p>Contact odds are how often online players' balls with the same contact, power and launch angle fall in. A
            game page's hit chance also knows where the ball landed and who fielded it, so the two can differ a lot.</p>
        </>}
      />
      <div className="controls">
        <label className="small">Character{" "}
          <select value={char} onChange={(e) => setChar(e.target.value)}>
            <option value="">All characters</option>
            {chars.map((c) => <option key={c}>{c}</option>)}
          </select>
        </label>
        {char && <button className="chip" onClick={() => setChar("")} aria-label={`Clear ${char}`}>{char} ✕</button>}
        {char && <Link className="small" to={`/characters/${encodeURIComponent(char)}?side=${whose}`}>{char}'s page</Link>}
        <OutcomeFilter groups={groups} onToggle={toggle} />
      </div>
      <Async state={ready}>
        {(h) => {
          const types = h.type_mix.map((t) => ({ ...t, name: TYPE_NAME[t.bb_type] }));
          const swings = [...h.swing_mix].sort((a, b) => b.n - a.n).map((s) => ({ ...s, name: SWING_NAME[s.swing_type ?? ""] ?? s.swing_type ?? "Unknown" }));
          const angles = [...h.angle_mix].reverse().map((b) => ({ ...b, name: bandLabel(b) }));
          const powers = [...h.power_mix].reverse().map((b) => ({ ...b, name: bandLabel(b, "") }));
          const swung = h.swung.n;
          const shown = h.spray.filter((p) => groups.has(groupOf(p.outcome ?? "").key));
          const thin = Boolean(char) || everyBall;
          const sprayShown = thin ? shown : shown.filter((p) => groupOf(p.outcome ?? "").key !== "out");
          const flightShown = thin ? shown : [...shown].sort((a, b) => (b.distance ?? 0) - (a.distance ?? 0)).slice(0, FLIGHT_TOP);
          const thinToggle = !char && (
            <button className="linkish small" aria-pressed={everyBall} onClick={() => setEveryBall(!everyBall)}>
              {everyBall ? "Fewer" : "Every ball"}
            </button>
          );
          const o = h.overall;
          return (
            <>
              <div className="tiles">
                <div className="tile"><div className="label">Balls in play</div><div className="value">{o.n}</div>
                  <div className="sub">{o.n - swung} bunt{o.n - swung === 1 ? "" : "s"}</div></div>
                <div className="tile"><div className="label">Became hits</div><div className="value">{pct(o.hit_rate)}</div>
                  <div className="sub">{h.swung.xba != null ? `swings ${pct(h.swung.hit_rate)} · contact odds ${pct(h.swung.xba)}` : "no contact odds yet"}</div></div>
                <div className="tile"><div className="label">Extra-base hits</div><div className="value">{pct(o.xbh_rate)}</div>
                  <div className="sub">{o.outcomes?.HR ?? 0} home run{o.outcomes?.HR === 1 ? "" : "s"}</div></div>
                <div className="tile"><div className="label">Average power</div><div className="value">{o.avg_power != null ? Math.round(o.avg_power) : "—"}</div>
                  <div className="sub">{o.avg_distance != null ? `${feet(o.avg_distance)} average distance` : ""}</div></div>
              </div>

              {/* The best and the most homers lead; the weakest regular is the bottom of the table. */}
              <Findings notes={[...(char ? [] : (team.data?.notes.batting ?? []).filter((n) => n.key !== "weak_bat")), ...h.notes]} />

              <section className="panel">
                <div className="panel-head">
                  <h2>Hitters</h2>
                  <div className="head-tools">
                    <span className="note">one row each · pick a name to filter the page{char ? <> · <Link to={`/characters/${encodeURIComponent(char)}?side=${whose}`}>{char}'s page</Link></> : null}</span>
                    {hitters.length ? <ColumnsToggle wide={wide} onChange={setWide} adds="wOBA, K %, xBA, vs community, balls in play, contact odds and more" /> : null}
                  </div>
                </div>
                {hitters.length ? (
                  <>
                    <StatTable rows={allChars ? hitters : kept}
                               columns={wide ? columns : columns.filter((c) => MAIN_COLS.has(c.key))}
                               initialSort="PA" rowKey={(r) => r.char} footer={footer} 
                               phone={wide ? undefined : ["char", "PA", "wrc", "abhr"]} phoneToggle={false} />
                    <div className="table-toggles">
                      <ShowMore folded={folded} open={allChars} onToggle={() => setAllChars(!allChars)} under={`${MIN_PA} PA`} />
                    </div>
                  </>
                ) : <p className="muted">No plate appearances yet.</p>}
              </section>

              <section className="panel">
                <div className="panel-head">
                  <h2>Launch fan</h2>
                  <span className="note">each swing leaves the bat at its launch angle · farther out = more power{h.angle_mix.some((b) => b.window) ? " · green = launch window" : ""}</span>
                </div>
                <div className="launch-grid">
                  <LaunchFan points={shown} bands={h.angle_mix} />
                  <div className="launch-side">
                    <h3>By launch angle</h3>
                    <OutcomeBars rows={angles} total={swung} label="Hit rate by launch angle" />
                    <h3>By ball power</h3>
                    <OutcomeBars rows={powers} total={swung} label="Hit rate by ball power" />
                  </div>
                </div>
                <div className="legend">
                  <LegendShapes inline />
                  <span className="muted">· bars: hit rate, split into singles, doubles/triples and homers; the pale track is outs</span>
                </div>
              </section>

              {/* Rio's sour / nice / perfect grade is where the ball met the bat, so it lives in
                  "Where on the bat" below rather than in a panel of its own here. */}
              <div className="grid grid-2">
                <section className="panel">
                  <div className="panel-head"><h2>Batted-ball type</h2><span className="note">bunts left out</span></div>
                  <OutcomeBars rows={types} total={swung} label="Hit rate by batted-ball type" />
                </section>
                <section className="panel">
                  <div className="panel-head"><h2>Swing</h2></div>
                  <OutcomeBars rows={swings} total={o.n} label="Hit rate by swing type" />
                </section>
              </div>

              <section className="panel">
                <div className="panel-head">
                  <h2>The pitch that was thrown</h2>
                  <span className="note">Curve, charge and changeup on pitches the bat met, including fouls. A strikeout usually has no contact row, so this is the ball that was hit. ★ is a star pitch.</span>
                </div>
                <PitchMix mix={h.pitch_mix} />
              </section>

              <section className="panel">
                <div className="panel-head">
                  <h2>Where on the bat</h2>
                  <span className="note">Rio grades each swing by where the ball meets the bat: Perfect on the sweet spot, then Nice, then Sour, mostly toward the hands. Every swing, whatever Show is set to · bunts left out</span>
                </div>
                <BatContact points={h.bat} />
              </section>

              <div className="grid grid-2">
                <section className="panel">
                  <div className="panel-head"><h2>Spray chart</h2>
                    <span className="note">{thin ? `${sprayShown.length} of ${h.spray.length} shown` : `the ${sprayShown.length} hits; pick a character for theirs`} {thinToggle}</span></div>
                  <SprayChart points={sprayShown} oddsLabel="contact odds" />
                </section>
                <section className="panel">
                  <div className="panel-head">
                    <h2>Ball flight</h2>
                    <span className="note">from the side · {thin ? "hover an arc" : `the ${flightShown.length} longest`} {thinToggle}</span>
                  </div>
                  <BallFlight points={flightShown} />
                </section>
              </div>
            </>
          );
        }}
      </Async>
    </div>
  );
}

/** Which outcomes the fan, spray chart and ball flight draw, keyed by their shapes. */
function OutcomeFilter({ groups, onToggle }: { groups: Set<string>; onToggle: (k: string) => void }) {
  return (
    <div className="outcome-filter" role="group" aria-label="Show outcomes on the charts">
      <span className="small muted">Show</span>
      {OUTCOME_GROUPS.map((g) => (
        <label key={g.key} className={groups.has(g.key) ? "on" : ""}>
          <input type="checkbox" checked={groups.has(g.key)} onChange={() => onToggle(g.key)} />
          <svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><Marker group={g.key} x={0} y={0} r={4} /></svg>
          {g.label}
        </label>
      ))}
    </div>
  );
}
