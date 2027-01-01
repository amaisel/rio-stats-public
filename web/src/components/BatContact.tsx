import { useState } from "react";
import type { BatPoint } from "../api";
import { pct } from "../format";
import { useWidth } from "../hooks";
import { OutcomeBars, type OutcomeRow } from "./OutcomeBars";

/** Rio's contact grades as stretches of the bat, end to hands. `spot` (batted.bat_spot) is
 *  0 at the sweet spot and 100 at the hands. Rio's cut between grades moves a little (Nice
 *  and Sour overlap near 50), so the chart shades each bar by the grade most of its balls got. */
const ZONES = [
  { key: "sour_end", name: "Sour, off the end", short: "Sour" },
  { key: "nice_end", name: "Nice, end side", short: "Nice" },
  { key: "sweet", name: "Sweet spot (Perfect)", short: "Sweet spot" },
  { key: "nice_hands", name: "Nice, hands side", short: "Nice" },
  { key: "sour_hands", name: "Sour, jammed", short: "Sour" },
] as const;
type ZoneKey = (typeof ZONES)[number]["key"];

const PUSH = [
  { key: "Towards Batter", name: "Toward the batter (pull)" },
  { key: "None", name: "Neither" },
  { key: "Away From Batter", name: "Away from the batter (push)" },
] as const;

/** Stacked bottom up: the hits sit on the baseline so their share reads straight off it. */
const PARTS = [
  { key: "HR", name: "Homer", color: "var(--s3)" },
  { key: "XBH", name: "Double or triple", color: "var(--opp)" },
  { key: "1B", name: "Single", color: "var(--you)" },
  { key: "OUT", name: "Out", color: "var(--line-strong)" },
] as const;
type Part = (typeof PARTS)[number]["key"];

const BIN = 5;
const ZONE_MIN_N = 4;
const LO = -65;
const HI = 100;

const isHit = (o: string) => o === "1B" || o === "2B" || o === "3B" || o === "HR";
const partOf = (o: string): Part => (o === "HR" ? "HR" : o === "2B" || o === "3B" ? "XBH" : o === "1B" ? "1B" : "OUT");

function rates(name: string, sel: BatPoint[]): OutcomeRow {
  const n = sel.length;
  const count = (k: string) => sel.filter((b) => b.outcome === k).length;
  const outcomes = { "1B": count("1B"), "2B": count("2B"), "3B": count("3B"), HR: count("HR") };
  const hits = outcomes["1B"] + outcomes["2B"] + outcomes["3B"] + outcomes.HR;
  return {
    name, n, hits, hit_rate: n ? hits / n : null, xbh_rate: n ? (hits - outcomes["1B"]) / n : null,
    outcomes, avg_distance: null, avg_power: null,
  };
}

const avg3 = (r: number | null) => (r == null ? "—" : r.toFixed(3).replace(/^0/, ""));

/** One sentence on what the bat says: the sweet spot against getting jammed. */
function takeaway(swings: BatPoint[]): string | null {
  const graded = swings.filter((p) => p.zone);
  if (graded.length < 10) return null;
  const jam = rates("", graded.filter((p) => p.zone === "sour_hands"));
  const rest = rates("", graded.filter((p) => p.zone !== "sour_hands"));
  const sweet = rates("", graded.filter((p) => p.zone === "sweet"));
  const hrs = graded.filter((p) => p.outcome === "HR").length;
  const parts: string[] = [];
  if (jam.n >= 5) {
    parts.push(`${pct(jam.n / graded.length)} of swings got jammed toward the hands and hit ${avg3(jam.hit_rate)}; ` +
      `everywhere else on the bat it's ${avg3(rest.hit_rate)}.`);
  }
  if (sweet.n && hrs) {
    const h = sweet.outcomes?.HR ?? 0;
    parts.push(`The sweet spot is only ${pct(sweet.n / graded.length)} of swings but ${h} of ${hrs} homers.`);
  }
  return parts.join(" ") || null;
}

interface Bin { c: number; n: number; hits: number; zones: Partial<Record<ZoneKey, number>>; zone?: ZoneKey; parts: Record<Part, number> }

/** Where on the bat each swing met the ball, end to hands, stacked by what came of it;
 *  under it the hit rate in each of Rio's contact grades and by push or pull. */
export function BatContact({ points }: { points: BatPoint[] }) {
  const [setRef, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const swings = points.filter((p) => !p.bunt);
  const placed = swings.filter((p) => p.spot != null);

  const bins: Bin[] = [];
  for (let c = LO; c <= HI; c += BIN) bins.push({ c, n: 0, hits: 0, zones: {}, parts: { HR: 0, XBH: 0, "1B": 0, OUT: 0 } });
  for (const p of placed) {
    // Centered on multiples of 5, so the middle bin is the heart of the sweet spot; 100 is Rio's cap.
    const i = Math.min(bins.length - 1, Math.max(0, Math.floor((p.spot! - LO + BIN / 2) / BIN)));
    bins[i].n += 1;
    bins[i].hits += isHit(p.outcome) ? 1 : 0;
    bins[i].parts[partOf(p.outcome)] += 1;
    if (p.zone) bins[i].zones[p.zone] = (bins[i].zones[p.zone] ?? 0) + 1;
  }
  for (const b of bins) {
    b.zone = (Object.entries(b.zones) as [ZoneKey, number][]).sort((a, z) => z[1] - a[1])[0]?.[0];
  }
  // Runs of bars that share a grade: one shaded band and one label each. A bar of under
  // ZONE_MIN_N balls doesn't start a run (two balls flip a grade back and forth); it joins
  // the run either side of it when they agree.
  const runs: { zone: ZoneKey; from: number; to: number }[] = [];
  for (const b of bins) {
    if (!b.zone || b.n < ZONE_MIN_N) continue;
    const last = runs[runs.length - 1];
    if (last && last.zone === b.zone) last.to = b.c;
    else runs.push({ zone: b.zone, from: b.c, to: b.c });
  }

  const zoneRows = ZONES.map((z) => rates(z.name, swings.filter((p) => p.zone === z.key))).filter((r) => r.n > 0);
  const pushRows = PUSH.map((g) => rates(g.name, swings.filter((p) => (p.push_pull ?? "None") === g.key))).filter((r) => r.n > 0);
  const graded = zoneRows.reduce((s, r) => s + r.n, 0);
  const line = takeaway(swings);

  const narrow = width < 520;
  const padL = 34, padR = 8, top = 22, plotH = narrow ? 150 : 200, axisH = 46;
  const height = top + plotH + axisH;
  const max = Math.max(1, ...bins.map((b) => b.n));
  const step = max > 60 ? 20 : max > 24 ? 10 : 5;
  const yMax = Math.ceil(max / step) * step;
  const X = (v: number) => padL + ((v - (LO - BIN / 2)) / (HI + BIN / 2 - (LO - BIN / 2))) * (width - padL - padR);
  const Y = (n: number) => top + plotH - (n / yMax) * plotH;
  const bw = Math.max(2, X(BIN) - X(0) - 2);
  const active = hover != null ? bins[hover] : null;

  return (
    <div className="bat-contact">
      {line && <p className="bat-takeaway">{line}</p>}
      {placed.length === 0 ? (
        <p className="muted">These games don't record where on the bat the ball was met.</p>
      ) : (
        <div ref={setRef} className="bat-chart">
          {width > 0 && (
            <svg width={width} height={height} role="img"
              aria-label={`${placed.length} swings by where on the bat they met the ball, from the end of the bat to the hands. ${line ?? ""}`}>
              {runs.map((r) => (
                <rect key={`${r.zone}${r.from}`} x={X(r.from - BIN / 2)} y={top} width={X(r.to + BIN / 2) - X(r.from - BIN / 2)} height={plotH}
                  fill={r.zone === "sweet" ? "color-mix(in srgb, var(--s3) 14%, transparent)"
                    : r.zone.startsWith("sour") ? "color-mix(in srgb, var(--line) 70%, transparent)" : "transparent"} />
              ))}
              {Array.from({ length: yMax / step + 1 }, (_, k) => k * step).map((t) => (
                <g key={t}>
                  <line x1={padL} x2={width - padR} y1={Y(t)} y2={Y(t)} stroke="var(--line)" />
                  <text x={padL - 6} y={Y(t) + 4} textAnchor="end" fill="var(--muted)" fontSize={11}>{t}</text>
                </g>
              ))}
              <text x={padL} y={12} fill="var(--muted)" fontSize={11}>balls</text>
              {bins.map((b, i) => {
                if (!b.n) return null;
                let acc = 0;
                const on = hover === i;
                return (
                  <g key={b.c} opacity={hover == null || on ? 1 : 0.55}>
                    {PARTS.map((p) => {
                      const v = b.parts[p.key];
                      if (!v) return null;
                      const y0 = Y(acc), y1 = Y(acc + v);
                      acc += v;
                      return <rect key={p.key} x={X(b.c) - bw / 2} y={y1} width={bw} height={Math.max(0, y0 - y1 - 1)} fill={p.color} />;
                    })}
                    <rect x={X(b.c) - bw / 2 - 1} y={top} width={bw + 2} height={plotH} fill="transparent"
                      onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} onClick={() => setHover(on ? null : i)} />
                  </g>
                );
              })}
              <line x1={padL} x2={width - padR} y1={Y(0)} y2={Y(0)} stroke="var(--line-strong)" />
              {runs.map((r, i) => {
                const lo = X(r.from - BIN / 2), hi = X(r.to + BIN / 2);
                const z = ZONES.find((q) => q.key === r.zone)!;
                const fits = hi - lo > (r.zone === "sweet" ? 0 : 30);
                return (
                  <g key={`${r.zone}${r.from}`}>
                    {i > 0 && <line x1={lo} x2={lo} y1={Y(0)} y2={Y(0) + 6} stroke="var(--line-strong)" />}
                    {fits && (
                      <text x={(lo + hi) / 2} y={Y(0) + 17} textAnchor="middle" fontSize={11}
                        fill={r.zone === "sweet" ? "var(--ink)" : "var(--muted)"} fontWeight={r.zone === "sweet" ? 600 : 400}>{z.short}</text>
                    )}
                  </g>
                );
              })}
              <text x={padL} y={height - 6} fill="var(--muted)" fontSize={11}>← end of the bat</text>
              <text x={width - padR} y={height - 6} textAnchor="end" fill="var(--muted)" fontSize={11}>toward the hands →</text>
            </svg>
          )}
          <p className="chart-tip bat-tip" aria-live="polite">
            {active
              ? `${active.zone ? `${ZONES.find((z) => z.key === active.zone)!.name}: ` : ""}${active.n} ball${active.n === 1 ? "" : "s"}, ` +
                `${active.hits} hit${active.hits === 1 ? "" : "s"} (${avg3(active.hits / active.n)}) · ` +
                `${active.parts["1B"]} single${active.parts["1B"] === 1 ? "" : "s"}, ${active.parts.XBH} double${active.parts.XBH === 1 ? "" : "s"} or triple${active.parts.XBH === 1 ? "" : "s"}, ${active.parts.HR} homer${active.parts.HR === 1 ? "" : "s"}`
              : "Hover or tap a bar for its balls."}
          </p>
          <div className="legend">
            {[...PARTS].reverse().map((p) => (
              <span key={p.key}><i className="swatch" style={{ background: p.color }} />{p.name}</span>
            ))}
          </div>
        </div>
      )}
      <div className="bat-bars">
        <div>
          <h3>By where on the bat</h3>
          <OutcomeBars rows={zoneRows} total={graded} label="Hit rate by where on the bat" />
        </div>
        <div>
          <h3>By push or pull</h3>
          <OutcomeBars rows={pushRows} total={swings.length} label="Hit rate by push or pull" />
        </div>
      </div>
    </div>
  );
}
