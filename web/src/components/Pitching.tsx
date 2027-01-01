import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { useApi, type ArsenalPitch, type PitcherOption, type Pitching, type PitchingBreakdown, type PitchStats,
  type SeqDot, type SeqRow } from "../api";
import { useLastLoaded, useWidth } from "../hooks";
import { ErrorBox, Loading } from "./Status";
import { pct, rate } from "../format";

/** Each pitch's color, the same everywhere in the breakdown. Checked as a set on the dark
 *  ground (lightness band, chroma, colorblind and normal-vision separation over every
 *  pair); the cyan, orange, green and red the rest of the dashboard means something by
 *  are left out. Every star pitch shares the gold: one character throws one kind. */
const PITCH_COLOR: Record<string, string> = {
  Charge: "#8887ee",
  Slider: "#af539c",
  Changeup: "#587519",
  Curve: "#5157ce",
};
const STAR_COLOR = "#b48226";

export function pitchColor(pitch: string): string {
  return pitch.startsWith("Star ") ? STAR_COLOR : PITCH_COLOR[pitch] ?? "var(--muted)";
}

const OUTCOMES = [
  { key: "K", label: "Strikeout", color: "#e9e6f2" },
  { key: "OUT", label: "Out", color: "var(--out)" },
  { key: "1B", label: "Single", color: "var(--you)" },
  { key: "2B", label: "Double", color: "var(--opp)" },
  { key: "3B", label: "Triple", color: "#ffb27a" },
  { key: "HR", label: "Home run", color: "var(--s3)" },
] as const;

/** How far a pitch's number has to sit from the pitcher's own all-pitch value to be
 *  called better or worse (3 points). */
const TILE_MARGIN = 0.03;

function tone(v: number | null, all: number | null, higherIsBetter: boolean): string {
  if (v == null || all == null) return "";
  const d = higherIsBetter ? v - all : all - v;
  return d >= TILE_MARGIN ? "delta-up" : d <= -TILE_MARGIN ? "delta-down" : "";
}

/** The arsenal that answers ← and →: the one last clicked, tapped or focused, else the
 *  first on the page. ↑ and ↓ only work with focus inside it, so the page still scrolls. */
let activeArsenal: string | null = null;

function typing(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.isContentEditable || ["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName));
}

function Arsenal({ b }: { b: PitchingBreakdown }) {
  const types = b.arsenal.types;
  const [sel, setSel] = useState(0);
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const touch = useRef<{ x: number; y: number } | null>(null);
  const i = Math.min(sel, types.length - 1);
  const step = (d: number) => setSel((s) => (Math.min(s, types.length - 1) + d + types.length) % types.length);

  useEffect(() => { setSel(0); }, [b.pitcher, b.pitches]);
  useEffect(() => {
    if (activeArsenal == null) activeArsenal = id;
    const onKey = (e: KeyboardEvent) => {
      if (activeArsenal !== id || typing(e.target) || e.altKey || e.ctrlKey || e.metaKey) return;
      const inside = !!box.current && box.current.contains(document.activeElement);
      const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1
        : inside && e.key === "ArrowDown" ? 1 : inside && e.key === "ArrowUp" ? -1 : 0;
      if (!d) return;
      e.preventDefault();
      step(d);
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (activeArsenal === id) activeArsenal = null;
    };
  });

  const t = types[i];
  if (!t) return null;
  const all = b.arsenal.all;
  const claim = () => { activeArsenal = id; };
  const color = pitchColor(t.pitch);
  return (
    <div className="arsenal" ref={box} onPointerDown={claim} onFocusCapture={claim}>
      <div className="ars-side">
        <h3 className="ars-name">{b.pitcher}</h3>
        <div className="small muted">
          {b.pitches} pitches · {b.batters} batters faced · {b.games} game{b.games === 1 ? "" : "s"}
        </div>
        {b.arsenal.read && <p className="ars-read">{b.arsenal.read}</p>}
        <div className="ars-mix" role="listbox" aria-label={`${b.pitcher}'s pitches`}>
          {types.map((p, k) => (
            <button key={p.pitch} role="option" aria-selected={k === i} className={k === i ? "on" : ""}
                    style={{ ["--c" as string]: pitchColor(p.pitch) }} onClick={() => setSel(k)}>
              <span className="ars-mix-name">{p.pitch}</span>
              <span className="ars-track"><i style={{ width: `${p.usage * 100}%` }} /></span>
              <span className="ars-mix-n">{pct(p.usage)}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="ars-detail" style={{ ["--c" as string]: color }}
           onTouchStart={(e) => { touch.current = { x: e.touches[0].clientX, y: e.touches[0].clientY }; }}
           onTouchEnd={(e) => {
             const s = touch.current;
             touch.current = null;
             if (!s) return;
             const dx = e.changedTouches[0].clientX - s.x, dy = e.changedTouches[0].clientY - s.y;
             if (Math.abs(dx) > 40 && Math.abs(dx) > 1.5 * Math.abs(dy)) step(dx < 0 ? 1 : -1);
           }}>
        <div className="ars-detail-head">
          <div>
            <h3 className="ars-pitch"><i className="swatch" style={{ background: color }} />{t.pitch}</h3>
            <div className="small muted">
              {t.thrown} thrown · {pct(t.usage)} of pitches{t.speed != null ? ` · speed ${Math.round(t.speed)}` : ""}
            </div>
          </div>
          {types.length > 1 && (
            <div className="ars-stepper">
              <button onClick={() => step(-1)} aria-label="Previous pitch">‹</button>
              <span className="small">{i + 1} of {types.length}</span>
              <button onClick={() => step(1)} aria-label="Next pitch">›</button>
            </div>
          )}
        </div>
        <div className="ars-tiles" aria-live="polite">
          <PitchTile label="Whiff %" value={pct(t.whiff_pct)} cls={tone(t.whiff_pct, all.whiff_pct, true)}
                     sub={`${t.whiffs} of ${t.swings} swings · all ${pct(all.whiff_pct)}`} />
          <PitchTile label="Swing %" value={pct(t.swing_pct)} sub={`all pitches ${pct(all.swing_pct)}`} />
          <PitchTile label="xBA against" value={b.has_xba ? rate(t.xba) : "—"} cls={tone(t.xba, all.xba, false)}
                     sub={`${rate(t.avg)} AVG · ${t.h} H in ${t.pa} PA${b.has_xba ? ` · all ${rate(all.xba)}` : ""}`} />
          <PitchTile label="K %" value={pct(t.k_pct)} cls={tone(t.k_pct, all.k_pct, true)}
                     sub={`${t.k} K · ${t.hr} HR`} />
        </div>
        <Outcomes s={t} />
        {t.thrown < b.arsenal.thin_thrown && (
          <p className="small muted">Only {t.thrown} thrown: too few to read much into.</p>
        )}
        {!b.has_xba && <p className="small muted">No xBA yet: it needs the community baselines (<code>rio baselines</code>).</p>}
      </div>

      <details className="ars-table">
        <summary>All pitches as a table</summary>
        <ArsenalTable b={b} selected={i} onSelect={setSel} />
      </details>
    </div>
  );
}

function PitchTile({ label, value, sub, cls = "" }: { label: string; value: string; sub: string; cls?: string }) {
  return (
    <div className="ars-tile">
      <div className="label">{label}</div>
      <div className={`value ${cls}`}>{value}</div>
      <div className="sub">{sub}</div>
    </div>
  );
}

function Outcomes({ s }: { s: PitchStats }) {
  const pa = s.pa;
  return (
    <div className="ars-out">
      <div className="small muted">How the {pa} plate appearance{pa === 1 ? "" : "s"} that ended on it went</div>
      {pa > 0 && (
        <div className="ars-out-bar" aria-hidden="true">
          {OUTCOMES.filter((o) => s.outcomes[o.key]).map((o) => (
            <i key={o.key} style={{ flexGrow: s.outcomes[o.key], background: o.color }} />
          ))}
        </div>
      )}
      <div className="ars-out-cells">
        {OUTCOMES.map((o) => {
          const n = s.outcomes[o.key];
          return (
            <div key={o.key} className={n ? "" : "zero"}>
              <span><i className="swatch" style={{ background: o.color }} /><b>{n}</b></span>
              <span className="small">{o.label}</span>
              <span className="small muted">{pa ? pct(n / pa) : "—"}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function ArsenalTable({ b, selected, onSelect }: { b: PitchingBreakdown; selected: number; onSelect: (i: number) => void }) {
  const row = (name: ReactNode, t: PitchStats, usage: number) => (
    <>
      <td>{name}</td><td>{t.thrown}</td><td>{pct(usage)}</td><td>{t.speed != null ? Math.round(t.speed) : "—"}</td>
      <td>{pct(t.swing_pct)}</td><td>{pct(t.whiff_pct)}</td><td>{t.pa}</td><td>{t.h}</td><td>{rate(t.avg)}</td>
      <td>{rate(t.xba)}</td><td>{t.k}</td><td>{t.hr}</td>
    </>
  );
  return (
    <div className="table-scroll">
      <table className="stats">
        <thead><tr>
          {["Pitch", "Thrown", "Usage", "Speed", "Swing %", "Whiff %", "PA", "H", "AVG", "xBA", "K", "HR"].map((h) => <th key={h} scope="col">{h}</th>)}
        </tr></thead>
        <tbody>
          {b.arsenal.types.map((t: ArsenalPitch, k) => (
            <tr key={t.pitch} className={`clickable${k === selected ? " on" : ""}`} onClick={() => onSelect(k)}>
              {row(<span><i className="swatch" style={{ background: pitchColor(t.pitch) }} />{t.pitch}</span>, t, t.usage)}
            </tr>
          ))}
          <tr className="total">{row("All", b.arsenal.all, 1)}</tr>
        </tbody>
      </table>
    </div>
  );
}

const X_MAX = 0.7;
const ROW_H = 30;
const GROUP_H = 26;

interface Tip { x: number; y: number; d: SeqDot; row: SeqRow }

/** One row per context; each pitch thrown there is a dot at its xBA against, sized by how
 *  often it was thrown there. Hollow means under `solid_ab` at-bats. No good/bad shading:
 *  only the pitches' colors. */
function DotPlot({ b, solidOnly }: { b: PitchingBreakdown; solidOnly: boolean }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [tip, setTip] = useState<Tip | null>(null);
  const seq = b.sequencing;
  const narrow = w < 520;
  const L = narrow ? 124 : 216;
  const R = 16;
  const top = 24;
  const sx = (v: number) => L + (Math.min(v, X_MAX) / X_MAX) * Math.max(10, w - L - R);
  // By default only dots with enough at-bats, and only rows that keep one.
  const keep = (d: SeqDot) => d.xba != null && (!solidOnly || d.xba_ab >= seq.solid_ab);
  const groups = seq.groups
    .map((g) => ({ ...g, rows: g.rows.filter((r) => r.dots.some(keep)) }))
    .filter((g) => g.rows.length);
  let y = top;
  const laid = groups.map((g) => {
    const gy = y;
    y += GROUP_H;
    const rows = g.rows.map((r) => { const ry = y + ROW_H / 2; y += ROW_H; return { r, y: ry }; });
    return { g, y: gy, rows };
  });
  const H = y + 34;
  const ticks = narrow ? [0, 0.2, 0.4, 0.6] : [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7];
  const overall = seq.overall_xba;
  const short = (label: string) => (narrow ? label.replace("Runners in scoring position", "Scoring position") : label);
  const tipText = (t: Tip) => (
    <>
      <div className="tip-title">{t.d.pitch} · {t.row.label}</div>
      <div>xBA {rate(t.d.xba)} over {t.d.xba_ab} at-bat{t.d.xba_ab === 1 ? "" : "s"}{t.d.xba_ab < seq.solid_ab ? " (few)" : ""}</div>
      <div>{pct(t.d.usage)} of pitches here ({t.d.thrown} of {t.row.n})</div>
      <div>{t.d.swings ? `${pct(t.d.whiff_pct)} whiff (${t.d.whiffs} of ${t.d.swings} swings)` : "no swings"}</div>
    </>
  );
  return (
    <div className="dotplot" ref={ref} onPointerLeave={() => setTip(null)}>
      {w > 0 && (
        <svg width={w} height={H} role="img"
             aria-label={`${b.pitcher}'s xBA against by pitch, after each pitch and by count, runners, outs and Star Chance`}
             onClick={(e) => { if (e.target === e.currentTarget) setTip(null); }}>
          {ticks.map((v) => (
            <g key={v}>
              <line x1={sx(v)} x2={sx(v)} y1={top - 6} y2={y} className="dp-grid" />
              <text x={sx(v)} y={12} className="dp-tick" textAnchor="middle">{v === 0 ? ".000" : rate(v)}</text>
            </g>
          ))}
          {laid.map(({ g, y: gy, rows }) => (
            <g key={g.title}>
              <text x={0} y={gy + 17} className="dp-group">{g.title.toUpperCase()}</text>
              {rows.map(({ r, y: ry }) => (
                <g key={r.key}>
                  <line x1={L} x2={w - R} y1={ry} y2={ry} className="dp-row" />
                  <text x={0} y={ry + 4} className="dp-label">{short(r.label)}<tspan className="dp-n" dx={5}>{r.n}</tspan></text>
                  {[...r.dots].filter(keep).sort((a, c) => c.usage - a.usage).map((d) => {
                    const cx = sx(d.xba!), rad = 3 + Math.sqrt(d.usage) * 11, c = pitchColor(d.pitch);
                    const hollow = d.xba_ab < seq.solid_ab;
                    const on = tip && tip.d === d;
                    const show = () => setTip({ x: cx, y: ry - rad, d, row: r });
                    return (
                      <g key={d.pitch} className="dp-dot" onPointerEnter={show}
                         onClick={(e) => { e.stopPropagation(); setTip(on ? null : { x: cx, y: ry - rad, d, row: r }); }}>
                        <circle cx={cx} cy={ry} r={rad + 4} fill="transparent" />
                        <circle cx={cx} cy={ry} r={rad} fill={hollow ? "none" : c}
                                stroke={hollow ? c : on ? "var(--ink)" : "var(--surface)"} strokeWidth={hollow ? 1.6 : on ? 2 : 1.5} />
                      </g>
                    );
                  })}
                </g>
              ))}
            </g>
          ))}
          {overall != null && (
            <g>
              <line x1={sx(overall)} x2={sx(overall)} y1={top - 6} y2={y + 4} className="dp-overall" />
              <text x={sx(overall)} y={y + 18} className="dp-axis" textAnchor={sx(overall) > w - 110 ? "end" : "middle"}>
                {b.pitcher} overall {rate(overall)}
              </text>
            </g>
          )}
          <text x={L} y={y + 32} className="dp-axis">← harder to hit</text>
        </svg>
      )}
      {tip && (
        <div className="chart-tip" style={{
          position: "absolute", left: Math.min(Math.max(tip.x, 90), w - 90), top: tip.y,
          transform: "translate(-50%, calc(-100% - 8px))", pointerEvents: "none", whiteSpace: "nowrap", zIndex: 3,
        }}>{tipText(tip)}</div>
      )}
    </div>
  );
}

function Sequencing({ b }: { b: PitchingBreakdown }) {
  const names = b.arsenal.types.map((t) => t.pitch);
  const [everyDot, setEveryDot] = useState(false);
  const solid = b.sequencing.solid_ab;
  const rows = b.sequencing.groups.flatMap((g) => g.rows);
  const thinRows = rows.filter((r) => !r.dots.some((d) => d.xba != null && d.xba_ab >= solid)).length;
  const thinDots = rows.flatMap((r) => r.dots).some((d) => d.xba != null && d.xba_ab < solid);
  return (
    <div className="sequencing">
      {b.sequencing.read && <p className="ars-read">{b.sequencing.read}</p>}
      <div className="legend" aria-label="Pitch colors">
        {names.map((p) => <span key={p}><i className="swatch round" style={{ background: pitchColor(p) }} />{p}</span>)}
        <span className="muted">· bigger = thrown more there{everyDot ? ` · hollow = under ${solid} at-bats` : ` · pitches with ${solid}+ at-bats`}</span>
        {thinDots && (
          <button className="linkish small" aria-pressed={everyDot} onClick={() => setEveryDot(!everyDot)}>
            {everyDot ? `Only ${solid}+ at-bats` : `Show thin ones too${thinRows ? ` (${thinRows} more row${thinRows === 1 ? "" : "s"})` : ""}`}
          </button>
        )}
      </div>
      {b.has_xba ? <DotPlot b={b} solidOnly={!everyDot} /> : (
        <p className="muted small">The dot plot places each pitch by xBA against, which needs the community baselines (<code>rio baselines</code>).</p>
      )}
      <p className="small muted">
        xBA against = expected hits per at-bat that ended on that pitch: a strikeout is 0, a ball in play its contact
        odds. "After" rows are the next pitch to the same batter in the same plate appearance. Count is strikes.
      </p>
    </div>
  );
}

/** Arsenal, then sequencing, for one pitcher. `picker` is the pitcher control. */
export function PitchingView({ b, picker, title = "Pitching" }: { b: PitchingBreakdown | null; picker?: ReactNode; title?: string }) {
  return (
    <>
      <section className="panel" aria-label={`${title}: arsenal`}>
        <div className="panel-head">
          <h2>{title}</h2>
          {picker}
        </div>
        {b ? <Arsenal b={b} /> : <p className="muted">No pitches thrown.</p>}
      </section>
      {b && (
        <section className="panel" aria-label="Sequencing">
          <div className="panel-head">
            <h2>Sequencing</h2>
            <span className="note">what follows each pitch, and the mix by count and situation · further left = harder to hit · hover or tap a dot</span>
          </div>
          <Sequencing b={b} />
        </section>
      )}
    </>
  );
}

/** Fetches /api/pitching (`query`: side=… or game=…) and shows the picked pitcher, with a
 *  picker when there's more than one. A game's pitchers are labelled whose they are. */
export function PitchingSection({ query, title, you = "you", onPick, pick, fixed = false }: {
  query: string;
  /** One pitcher only (a character's page): no picker. */
  fixed?: boolean;
  title?: string;
  you?: string;
  /** Controlled pick (a page that keeps it in the URL); else the section keeps its own. */
  pick?: string;
  onPick?: (key: string) => void;
}) {
  const [own, setOwn] = useState("");
  const key = pick ?? own;
  const [team, char] = key.includes("|") ? key.split("|") : ["", key];
  const params = new URLSearchParams(query);
  if (char) params.set("char", char);
  if (team) params.set("team", team);
  const state = useLastLoaded(useApi<Pitching>(`/api/pitching?${params}`));
  const setKey = (k: string) => (onPick ? onPick(k) : setOwn(k));
  const d = state.data;
  if (state.error && !d) return <section className="panel"><ErrorBox error={state.error} /></section>;
  if (!d) return <section className="panel"><div className="panel-head"><h2>{title ?? "Pitching"}</h2></div><Loading /></section>;
  const optKey = (p: PitcherOption) => (p.team ? `${p.team}|${p.char}` : p.char);
  const selected = d.selected ? optKey({ ...d.selected, pitches: 0 }) : "";
  const picker = !fixed && d.pitchers.length > 1 ? (
    <label className="small">Pitcher{" "}
      <select value={selected} onChange={(e) => setKey(e.target.value)}>
        {d.pitchers.map((p) => (
          <option key={optKey(p)} value={optKey(p)}>
            {p.char}{p.whose === "mine" && d.game_id != null ? ` (${you})` : p.whose === "opp" && d.game_id != null ? " (opponent)" : ""} · {p.pitches} pitches
          </option>
        ))}
      </select>
    </label>
  ) : null;
  return (
    <div className="stack" aria-busy={state.loading}>
      <PitchingView b={d.breakdown} picker={picker} title={title} />
    </div>
  );
}
