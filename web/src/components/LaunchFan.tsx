import { useMemo, useState } from "react";
import type { Band, SprayPoint } from "../api";
import { useWidth } from "../hooks";
import { OUTCOME_LABEL, feet, pct } from "../format";
import { Marker, OUTCOME_GROUPS, groupOf } from "./SprayChart";

/** The fan's angles, in degrees: balls outside are drawn at its edge. */
const A_MIN = -10;
const A_MAX = 60;
/** Ball power at the origin and at the rim. */
const P_MIN = 40;
const P_MAX = 200;
const RINGS = [80, 120, 160];
const MAX_R = 440;
const PAD = { left: 14, right: 74, top: 44, bottom: 40 };

const rad = (deg: number) => (deg * Math.PI) / 180;
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

function bandSpan(b: Band): [number, number] {
  return [b.lo ?? A_MIN, b.hi ?? A_MAX];
}

/** Each swing's ball drawn from the bat at its launch angle, as far out as its power.
 *  Wedges are the launch-angle bands, the launch window's tinted; the rim says how often
 *  each band fell in. */
export function LaunchFan({ points, bands }: { points: SprayPoint[]; bands: Band[] }) {
  const [wrap, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const R = clamp(width - PAD.left - PAD.right, 120, MAX_R);
  const ox = PAD.left;
  const oy = PAD.top + R * Math.sin(rad(A_MAX));
  const H = oy + R * Math.sin(rad(-A_MIN)) + PAD.bottom;
  const at = (deg: number, r: number) => [ox + r * Math.cos(rad(deg)), oy - r * Math.sin(rad(deg))] as const;
  const radius = (p: number) => (R * (clamp(p, P_MIN, P_MAX) - P_MIN)) / (P_MAX - P_MIN);

  const balls = useMemo(() => points
    .map((p, i) => ({ p, i }))
    .filter(({ p }) => !p.bunt && p.power != null && p.launch_angle != null)
    // Outs underneath, homers on top.
    .sort((a, b) => OUTCOME_GROUPS.indexOf(groupOf(a.p.outcome ?? "")) - OUTCOME_GROUPS.indexOf(groupOf(b.p.outcome ?? ""))),
  [points]);

  if (!width) return <div ref={wrap} style={{ minHeight: 300 }} />;
  const placed = balls.map((b) => {
    const [x, y] = at(clamp(b.p.launch_angle!, A_MIN, A_MAX), radius(b.p.power!));
    return { ...b, x, y };
  });
  const active = hover != null ? placed.find((b) => b.i === hover) ?? null : null;

  const wedge = (a0: number, a1: number, r0: number, r1: number) => {
    const [x0, y0] = at(a0, r1), [x1, y1] = at(a1, r1), [x2, y2] = at(a1, r0), [x3, y3] = at(a0, r0);
    return `M ${x0} ${y0} A ${r1} ${r1} 0 0 0 ${x1} ${y1} L ${x2} ${y2} A ${r0} ${r0} 0 0 1 ${x3} ${y3} Z`;
  };
  const ring = (r: number) => {
    const [x0, y0] = at(A_MIN, r), [x1, y1] = at(A_MAX, r);
    return `M ${x0} ${y0} A ${r} ${r} 0 0 0 ${x1} ${y1}`;
  };

  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const mx = e.clientX - box.left, my = e.clientY - box.top;
    let hit: { i: number; d: number } | null = null;
    for (const b of placed) {
      const d = Math.hypot(b.x - mx, b.y - my);
      if (d < 14 && (!hit || d < hit.d)) hit = { i: b.i, d };
    }
    setHover(hit?.i ?? null);
  };

  return (
    <div ref={wrap} style={{ position: "relative" }}>
      <svg className="fan" width={width} height={H} role="img"
           aria-label={`Launch fan: ${balls.length} swings by launch angle and ball power. ` +
             bands.filter((b) => b.n).map((b) => `${bandLabel(b)}: ${pct(b.hit_rate)} hits in ${b.n}`).join("; ")}
           onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
        {bands.map((b) => {
          const [a0, a1] = bandSpan(b);
          return (
            <path key={`w${a0}`} d={wedge(a0, a1, radius(P_MIN + 1), R)}
                  fill={b.window ? "var(--win)" : "var(--grass)"} fillOpacity={b.window ? 0.13 : 0.5}
                  stroke="var(--line)" strokeWidth={1} />
          );
        })}
        {RINGS.map((p) => <path key={p} d={ring(radius(p))} fill="none" stroke="var(--line-strong)" strokeDasharray="3 4" />)}
        <path d={ring(R)} fill="none" stroke="var(--line-strong)" />
        {[...RINGS, P_MAX].map((p) => {
          const [x, y] = at(A_MIN, radius(p));
          return <text key={`p${p}`} x={x} y={y + 16} textAnchor="middle" className="axis-label">{p}</text>;
        })}
        <text x={ox + R / 2} y={H - 6} textAnchor="middle" className="axis-label">ball power →</text>
        {placed.map((b) => (
          <Marker key={b.i} group={groupOf(b.p.outcome ?? "").key} x={b.x} y={b.y}
                  r={b.i === hover ? 5 : 3.4} active={b.i === hover} />
        ))}
        {bands.map((b) => {
          const [a0, a1] = bandSpan(b);
          const mid = (a0 + a1) / 2;
          const [x, y] = at(mid, R + 10);
          return (
            <g key={`l${a0}`} className={`fan-band${b.window ? " window" : ""}`}>
              <text x={x} y={y} dy="-0.1em" textAnchor="start">
                <tspan className="fan-rate">{b.n ? pct(b.hit_rate) : "—"}</tspan>
                <tspan x={x} dy="1.25em" className="fan-n">{bandLabel(b)} · {b.n}</tspan>
              </text>
            </g>
          );
        })}
        <circle cx={ox} cy={oy} r={4} fill="var(--ink-2)" />
      </svg>
      {active && (
        <div className="chart-tip" style={{
          position: "absolute", left: active.x, top: active.y, transform: "translate(-50%, calc(-100% - 10px))",
          pointerEvents: "none", whiteSpace: "nowrap", zIndex: 3,
        }}>
          <div className="tip-title">{active.p.char}: {active.p.label ?? OUTCOME_LABEL[active.p.outcome ?? ""] ?? active.p.outcome}</div>
          power {Math.round(active.p.power!)} · {Math.round(active.p.launch_angle!)}°
          {active.p.distance != null ? ` · ${feet(active.p.distance)}` : ""}
          {active.p.xba != null ? ` · contact odds ${pct(active.p.xba)}` : ""}
        </div>
      )}
    </div>
  );
}

export function bandLabel(b: Band, unit = "°"): string {
  if (b.lo == null) return `<${b.hi}${unit}`;
  if (b.hi == null) return `${b.lo}${unit}+`;
  return unit === "°" ? `${b.lo}–${b.hi}°` : `${b.lo}–${b.hi - 1}`;
}
