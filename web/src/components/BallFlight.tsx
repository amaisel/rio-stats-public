import { useMemo, useState } from "react";
import type { SprayPoint } from "../api";
import { sprayXY } from "../api";
import { useWidth } from "../hooks";
import { FT_PER_M, OUTCOME_LABEL, pct } from "../format";
import { OUTCOME_GROUPS, groupOf } from "./SprayChart";

const M = { left: 40, right: 24, top: 24, bottom: 30 };

/** Every ball in play from the side: distance out, peak height up, in feet. A ball's arc is
 *  a parabola through home and its landing spot that tops out at its recorded max height. */
export function BallFlight({ points }: { points: SprayPoint[] }) {
  const [wrap, W] = useWidth<HTMLElement>();
  const H = Math.round(Math.min(320, Math.max(200, W * 0.36)));
  const [hover, setHover] = useState<number | null>(null);
  const balls = useMemo(() => points
    .map((p, i) => {
      const h = p.height ?? p.max_height ?? null;
      return { ...sprayXY(p), raw: p, i, d: p.distance != null ? p.distance * FT_PER_M : null, h: h != null ? h * FT_PER_M : null };
    })
    .filter((b): b is typeof b & { d: number; h: number } => b.d != null && b.h != null && b.d > 0)
    // Outs underneath, homers on top.
    .sort((a, b) => OUTCOME_GROUPS.indexOf(groupOf(a.outcome)) - OUTCOME_GROUPS.indexOf(groupOf(b.outcome))),
  [points]);

  if (!balls.length) return <p className="muted">No balls in play with distance and height yet.</p>;
  if (!W) return <figure ref={wrap} style={{ margin: 0, minHeight: 200 }} />;

  const xStep = W < 480 ? 100 : 50;
  const xMax = Math.max(350, Math.ceil(Math.max(...balls.map((b) => b.d)) / 50) * 50);
  const yMax = Math.max(100, Math.ceil(Math.max(...balls.map((b) => b.h)) / 25) * 25);
  const x = (v: number) => M.left + (v / xMax) * (W - M.left - M.right);
  const y = (v: number) => H - M.bottom - (v / yMax) * (H - M.top - M.bottom);
  const arc = (d: number, h: number) => `M ${x(0)} ${y(0)} Q ${x(d / 2)} ${y(2 * h)} ${x(d)} ${y(0)}`;
  const longest = balls.reduce((a, b) => (b.d > a.d ? b : a));
  const active = hover != null ? balls.find((b) => b.i === hover) ?? null : null;

  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const pt = { x: e.clientX - box.left, y: e.clientY - box.top };
    const scaleX = (W - M.left - M.right) / xMax;
    const mx = (pt.x - M.left) / scaleX;
    let best: { i: number; gap: number } | null = null;
    for (const b of balls) {
      if (mx < 0 || mx > b.d) continue;
      const u = mx / b.d;
      const gap = Math.abs(y(4 * b.h * u * (1 - u)) - pt.y);
      if (gap < 10 && (!best || gap < best.gap)) best = { i: b.i, gap };
    }
    setHover(best?.i ?? null);
  };

  return (
    <figure ref={wrap} style={{ margin: 0, position: "relative" }}>
      <svg className="flight" width={W} height={H} role="img"
           aria-label={`Ball flight: ${balls.length} balls in play; the longest went ${Math.round(longest.d)} feet`}
           onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
        {Array.from({ length: Math.floor(yMax / 25) + 1 }, (_, k) => k * 25).map((v) => (
          <g key={`y${v}`}>
            <line x1={M.left} x2={W - M.right} y1={y(v)} y2={y(v)} stroke="var(--line)" />
            <text x={M.left - 6} y={y(v)} dy="0.32em" textAnchor="end" className="axis-label">{v}</text>
          </g>
        ))}
        {Array.from({ length: Math.floor(xMax / xStep) + 1 }, (_, k) => k * xStep).map((v) => (
          <text key={`x${v}`} x={x(v)} y={H - M.bottom + 16} textAnchor="middle" className="axis-label">{v} ft</text>
        ))}
        <line x1={M.left} x2={W - M.right} y1={y(0)} y2={y(0)} stroke="var(--line-strong)" />
        {balls.map((b) => {
          const g = groupOf(b.outcome);
          const on = b.i === hover;
          return (
            <path key={b.i} d={arc(b.d, b.h)} fill="none" stroke={g.color}
                  strokeWidth={on ? 2.6 : g.key === "out" ? 1 : 1.4}
                  strokeOpacity={hover == null ? (g.key === "out" ? 0.35 : 0.7) : on ? 1 : 0.15} />
          );
        })}
        {active == null && (
          <g>
            <circle cx={x(longest.d)} cy={y(0)} r={3.5} fill={groupOf(longest.outcome).color} stroke="var(--panel)" strokeWidth={1.5} />
            <line x1={x(longest.d)} x2={x(longest.d)} y1={y(0) - 4} y2={M.top - 6} stroke="var(--line-strong)" strokeDasharray="2 3" />
            <text x={x(longest.d) - 6} y={M.top - 10} textAnchor="end" className="flight-note">
              Longest: {longest.char} {Math.round(longest.d)} ft
            </text>
          </g>
        )}
      </svg>
      {active && (
        <div className="chart-tip" style={{
          position: "absolute", left: x(active.d / 2), top: y(active.h),
          transform: "translate(-50%, calc(-100% - 8px))", pointerEvents: "none", whiteSpace: "nowrap", zIndex: 3,
        }}>
          <div className="tip-title">{active.char}: {active.raw.label ?? OUTCOME_LABEL[active.outcome] ?? active.outcome}</div>
          {Math.round(active.d)} ft out · {Math.round(active.h)} ft high
          {active.power != null ? ` · power ${Math.round(active.power)}` : ""}
          {active.raw.launch_angle != null ? ` · ${Math.round(active.raw.launch_angle)}°` : ""}
          {active.raw.xba != null ? ` · contact odds ${pct(active.raw.xba)}` : ""}
        </div>
      )}
      <div className="legend" aria-label="Legend">
        {OUTCOME_GROUPS.map((g) => (
          <span key={g.key}>
            <svg width="18" height="10" aria-hidden="true"><path d="M1 9 Q 9 -5 17 9" fill="none" stroke={g.color} strokeWidth={2} /></svg>
            {g.label}
          </span>
        ))}
        <span className="muted">· x = distance, y = peak height, in feet</span>
      </div>
    </figure>
  );
}
