import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { fieldingHas, useApi, type FieldingData, type FieldingRating, type FieldingRow, type Whose } from "../api";
import { PageHead } from "../components/PageHead";
import { Runs } from "../components/Runs";
import { StatTable, type Column } from "../components/StatTable";
import { Async } from "../components/Status";
import { WhosePicker } from "../components/Whose";
import { num, runs } from "../format";
import { useLastLoaded, useWhose } from "../hooks";
import { MIN_FIELD_BALLS, MIN_FIELD_BATTERS, splitSample } from "../sample";
import { Findings } from "../components/Findings";

/** Fielder rows shown before "Show all": the best and the worst by best guess. */
const TOP_ROWS = 10;
const BOTTOM_ROWS = 5;

function errorsTitle(r: FieldingRating) {
  const parts = [`${r.input} input`, `${r.chem} chemistry`];
  if (r.misplays) parts.push(`${r.misplays} misplay${r.misplays === 1 ? "" : "s"} (bobbles, fumbles)`);
  if (r.stuns) parts.push(`${r.stuns} stunned by a special ball, not counted as errors`);
  return parts.join(" · ");
}

const columns = (whose: Whose, has: ReturnType<typeof fieldingHas>): Column<FieldingRow>[] => [
  ...baseColumns(whose).filter((c) => (c.key !== "arm" || has.arm) && (c.key !== "dp" || has.dp) && (c.key !== "community" || has.community)),
];

const baseColumns = (whose: Whose): Column<FieldingRow>[] => [
  { key: "char", label: "Character", value: (r) => r.char,
    render: (r) => <Link to={`/characters/${encodeURIComponent(r.char)}?side=${whose}`}>{r.char}</Link> },
  { key: "pos", label: "Pos", value: (r) => r.pos },
  { key: "batters", label: "Batters", title: "Batters faced while playing this position", value: (r) => r.batters },
  { key: "balls", label: "Balls", title: "Balls in play this fielder reached first", value: (r) => r.balls },
  { key: "hits_saved", label: "Hits saved", title: "Hits an average fielder allows on these balls, minus the hits that fell in", value: (r) => r.hits_saved,
    render: (r) => <Runs v={r.hits_saved} /> },
  { key: "range", label: "Range", title: "Runs saved on the balls fielded, against an average fielder on the same balls", value: (r) => r.range_runs,
    render: (r) => <Runs v={r.range_runs} /> },
  { key: "arm", label: "Arm", title: "Runs saved by holding or throwing out runners on outfield hits and caught flies", value: (r) => r.arm_runs,
    render: (r) => <span title={`${r.kills} thrown out in ${r.arm_chances} chance${r.arm_chances === 1 ? "" : "s"}`}>{r.arm_chances ? <Runs v={r.arm_runs} /> : <span className="muted">·</span>}</span> },
  { key: "dp", label: "DP", title: "Runs saved turning double plays on ground balls with a runner on first", value: (r) => r.dp_runs,
    render: (r) => <span title={`${r.dps} turned of ${r.dp_chances}`}>{r.dp_chances ? <Runs v={r.dp_runs} /> : <span className="muted">·</span>}</span> },
  { key: "runs", label: "Runs", title: "Fielding runs: range + arm + double plays", value: (r) => r.runs, render: (r) => <Runs v={r.runs} /> },
  { key: "per100", label: "Yours", title: "Fielding runs per 100 batters at this position, in your games", value: (r) => r.per100,
    render: (r) => <Runs v={r.per100} digits={2} /> },
  { key: "community", label: "Community", title: "The same character at this position in community games, per 100 batters (regressed)", value: (r) => r.community?.regressed.per100,
    render: (r) => <Runs v={r.community?.regressed.per100} digits={2} /> },
  { key: "best", label: "Best guess", title: "Yours, pulled toward the community rating over the first few hundred batters there. Use this one to pick.",
    value: (r) => r.regressed.per100, render: (r) => <b><Runs v={r.regressed.per100} digits={2} /></b> },
  { key: "errors", label: "E", title: "Errors (input and chemistry); hover a number for the split", value: (r) => r.errors,
    render: (r) => <span title={errorsTitle(r)}>{r.errors}{r.misplays ? <span className="muted small"> +{r.misplays}m</span> : null}</span> },
];

type GridSource = "community" | "yours";

/** Characters × positions, each cell a rating per 100 batters; the row's best spot is boxed. */
function PositionGrid({ data, source, everyone }: { data: FieldingData; source: GridSource; everyone: boolean }) {
  const yours = new Set(data.rows.map((r) => r.char));
  const cells = useMemo(() => {
    const out: Record<string, Record<string, { v: number | null; batters: number }>> = {};
    if (source === "community") {
      for (const [char, byPos] of Object.entries(data.community)) {
        out[char] = Object.fromEntries(Object.entries(byPos).map(([pos, r]) => [pos, { v: r.regressed.per100, batters: r.batters }]));
      }
    } else {
      for (const r of data.rows) (out[r.char] ??= {})[r.pos] = { v: r.regressed.per100, batters: r.batters };
    }
    return out;
  }, [data, source]);
  // The grid answers "where should X play?", so by default it lists only characters seen at
  // two or more positions (and, from the community, only yours).
  const chars = Object.keys(cells)
    .filter((c) => everyone || ((source === "yours" || yours.has(c)) && Object.keys(cells[c]).length >= 2))
    .sort((a, b) => Number(yours.has(b)) - Number(yours.has(a)) || a.localeCompare(b));
  const all = Object.values(cells).flatMap((r) => Object.values(r).map((c) => Math.abs(c.v ?? 0)));
  const scale = Math.max(0.5, ...all);
  const minN = source === "community" ? data.min_batters : 30;
  if (!chars.length) return <p className="muted">No one to show yet.</p>;
  return (
    <div className="table-wrap">
      <table className="stats fgrid">
        <thead>
          <tr>
            <th scope="col">Character</th>
            {data.positions.map((p) => <th key={p} scope="col">{p}</th>)}
          </tr>
        </thead>
        <tbody>
          {chars.map((char) => {
            const row = cells[char];
            const trusted = data.positions.filter((p) => row[p]?.v != null && row[p].batters >= minN);
            const best = trusted.reduce<string | null>((b, p) => (b == null || row[p].v! > row[b].v! ? p : b), null);
            return (
              <tr key={char}>
                <th scope="row"><Link to={`/characters/${encodeURIComponent(char)}`}>{char}</Link>{yours.has(char) && source === "community" ? <span className="fgrid-you" title="On your team"> ●</span> : null}</th>
                {data.positions.map((p) => {
                  const c = row[p];
                  if (!c || c.v == null) return <td key={p} className="fgrid-empty">·</td>;
                  const t = Math.min(1, Math.abs(c.v) / scale);
                  const hue = c.v >= 0 ? "var(--win)" : "var(--loss)";
                  const faint = c.batters < minN;
                  return (
                    <td key={p} className={`fgrid-cell${faint ? " faint" : ""}${p === best ? " best" : ""}`}
                        style={{ background: `color-mix(in srgb, ${hue} ${Math.round(8 + t * 47)}%, var(--panel))` }}
                        title={`${char} at ${p}: ${runs(c.v, 2)} runs per 100 batters over ${c.batters} batters${faint ? " (few batters, so it says little)" : ""}`}>
                      {runs(c.v, 1)}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function Fielding() {
  const [whose, setWhose] = useWhose();
  const state = useLastLoaded(useApi<FieldingData>(`/api/fielding?side=${whose}`));
  const [everyone, setEveryone] = useState(false);
  const [allRows, setAllRows] = useState(false);
  const [picked, setPicked] = useState<GridSource | null>(null);
  return (
    <div className="stack" aria-busy={state.loading}>
      <PageHead
        title="Fielding"
        intro="Who saves runs in the field, and where each character plays best. Every number is runs above an average fielder at that position."
        actions={<WhosePicker value={whose} onChange={setWhose} />}
        about={
          <>
            <p>
              Each ball in play is set against what an average fielder does with a ball that came down in the same spot
              (the landing model, with no adjustment for who was fielding). <b>Range</b> is the runs saved on those balls,
              <b> arm</b> the runs saved holding or throwing out runners on outfield hits and caught flies, and <b>DP</b> the
              runs saved turning double plays. Arm and double plays are measured against how often the community's fielders
              manage the same play.
            </p>
            <p>
              Rio logs only the first fielder to touch the ball, so a relay or the pivot on a double play is credited to the first fielder.
              A chemistry error is partly the receiver's, but the receiver isn't logged either. Stuns from a special ball
              (Fireball, Garlic knockout) are listed but not counted as errors.
            </p>
            <p>
              Rates are per 100 batters faced at the position. <b>Best guess</b> pulls your number toward the same character's
              community rating over the first {state.data?.k.batters ?? 300} batters at the position. The community is online
              games between people, not the CPU.
            </p>
          </>
        }
      />
      <Async state={state}>
        {(d) => {
          const hasCommunity = Object.keys(d.community).length > 0;
          const source: GridSource = picked ?? (hasCommunity ? "community" : "yours");
          const total = d.rows.reduce((s, r) => s + r.runs, 0);
          const balls = d.rows.reduce((s, r) => s + r.balls, 0);
          const errors = d.rows.reduce((s, r) => s + r.errors, 0);
          const split = splitSample(d.rows, (r) => r.batters >= MIN_FIELD_BATTERS);
          const big = split.kept.length ? split.kept : d.rows;
          // The ends are the story: the best ten and worst five by best guess, the middle behind "Show all".
          const ranked = [...big].sort((a, b) => (b.regressed.per100 ?? 0) - (a.regressed.per100 ?? 0));
          const kept = ranked.length > TOP_ROWS + BOTTOM_ROWS ? [...ranked.slice(0, TOP_ROWS), ...ranked.slice(-BOTTOM_ROWS)] : ranked;
          const folded = d.rows.length - kept.length;
          const has = fieldingHas(d.rows, hasCommunity);
          const missing = [!has.arm && "arm", !has.dp && "double-play", !has.community && "community"].filter(Boolean);
          const top = d.rows.filter((r) => r.regressed.per100 != null && r.balls >= MIN_FIELD_BALLS)
            .sort((a, b) => b.regressed.per100! - a.regressed.per100!)[0];
          return (
            <>
              <div className="tiles">
                <div className="tile"><div className="label">Fielding runs</div><div className="value"><Runs v={total} /></div>
                  <div className="sub">range + arm + double plays</div></div>
                <div className="tile"><div className="label">Errors</div><div className="value">{errors}</div>
                  <div className="sub">{num(balls ? (100 * errors) / balls : null, 1)} per 100 balls</div></div>
                <div className="tile"><div className="label">Best glove</div><div className="value fld-best">{top ? top.char : "—"}</div>
                  <div className="sub">{top ? `${top.pos} · ${runs(top.regressed.per100, 2)} per 100 batters, best guess` : `no one with ${MIN_FIELD_BALLS}+ balls yet`}</div></div>
              </div>

              {/* Total runs and the best glove are the tiles above. */}
              <Findings notes={d.notes} skip={["total", "best_glove"]} />

              <section className="panel">
                <div className="panel-head">
                  <h2>{whose === "mine" ? "Your fielders" : whose === "opp" ? "Opponents' fielders" : "Every fielder"}</h2>
                  <span className="note">one row per character and position · hover a heading for what it means</span>
                </div>
                {d.rows.length ? (
                  <StatTable rows={allRows ? d.rows : kept} columns={columns(whose, has)} initialSort="best" rowKey={(r) => `${r.char}:${r.pos}`} phone={["char", "pos", "best"]}
                             caption={`Rates are fielding runs per 100 batters. Best guess is regressed toward the community over ${d.k.batters} batters${hasCommunity ? "" : " (toward average until the community table exists)"}. A small "m" after errors counts misplays.${missing.length ? ` No ${missing.join(", ")} columns yet: they fill in once the Mac runs rio baselines.` : ""}`} />
                ) : <p className="muted">No fielding plays yet.</p>}
                {folded > 0 && (
                  <button className="linkish small show-more" aria-expanded={allRows} onClick={() => setAllRows(!allRows)}>
                    {allRows ? `Show only the best ${TOP_ROWS} and worst ${BOTTOM_ROWS}`
                      : `Show all ${d.rows.length}${split.folded ? `, with the ${split.folded} under ${MIN_FIELD_BATTERS} batters` : ""}`}
                  </button>
                )}
              </section>

              <section className="panel">
                <div className="panel-head">
                  <h2>Who plays where</h2>
                  <div className="controls" style={{ margin: 0 }}>
                    <div className="seg" role="group" aria-label="Grid source">
                      <button aria-pressed={source === "community"} onClick={() => setPicked("community")}>Community</button>
                      <button aria-pressed={source === "yours"} onClick={() => setPicked("yours")}>Your games</button>
                    </div>
                    {(source === "yours" || hasCommunity) && (
                      <button className="linkish small" aria-pressed={everyone} onClick={() => setEveryone(!everyone)}>
                        {everyone ? (source === "community" ? "Only yours, at 2+ positions" : "Only 2+ positions") : "Show everyone"}
                      </button>
                    )}
                  </div>
                </div>
                <p className="small muted">
                  Fielding runs per 100 batters at each position{source === "community" ? ", across community games" : ", best guess from your games"}.
                  {everyone ? "" : `Characters seen at two or more positions${source === "community" ? " on your team" : ""}. `}
                  Each character's best spot is boxed; pale cells have under {source === "community" ? d.min_batters : 30} batters and aren't boxed.
                </p>
                {source === "community" && !hasCommunity ? (
                  <p className="empty-state">No community fielding table yet. Run <code>uv run rio baselines</code> to build it.</p>
                ) : <PositionGrid data={d} source={source} everyone={everyone} />}
              </section>
            </>
          );
        }}
      </Async>
    </div>
  );
}
