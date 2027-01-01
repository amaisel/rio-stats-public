import { useId, useState } from "react";
import type { FenceSlice, SprayPoint } from "../api";
import { sprayXY } from "../api";
import { OUTCOME_LABEL, feet, halfInning, pct, signed } from "../format";

// Rio landing coordinates, in metres: z = distance toward center field, x < 0 = left field.
/** The generic fence, for charts that mix parks or before a park's fence is mapped. */
export const FENCE = 92;
/** Deep enough for the deepest fence (~100 in CF) and the homers past it. */
export const VIEW = { minX: -FENCE * 0.78, maxX: FENCE * 0.78, maxZ: 106 };
/** Home to first. The game puts 1B at (18.95, 19.4), 2B at (0.1, 39.0) and the mound at (0, 18.5). */
export const BASE_DIST = 27.1;
/** Field (x, z) to SVG y. */
export const toY = (z: number) => VIEW.maxZ - z;

function arc(r: number) {
  const a = Math.PI / 4;
  return `M ${-r * Math.sin(a)} ${toY(r * Math.cos(a))} A ${r} ${r} 0 0 1 ${r * Math.sin(a)} ${toY(r * Math.cos(a))}`;
}

const at = (deg: number, r: number) => {
  const a = (deg * Math.PI) / 180;
  return [r * Math.sin(a), toY(r * Math.cos(a))] as const;
};

/** The fence from the left-field line to the right: a park's slices (through each
 *  slice's middle, out to the lines) or the generic arc. */
function fencePoints(fence: FenceSlice[] | null | undefined): (readonly [number, number])[] | null {
  if (!fence?.length) return null;
  const width = fence.length > 1 ? fence[1].deg - fence[0].deg : 2;
  return [
    at(fence[0].deg, fence[0].est),
    ...fence.map((f) => at(f.deg + width / 2, f.est)),
    at(fence[fence.length - 1].deg + width, fence[fence.length - 1].est),
  ];
}

/** Grass, mowing stripes, dirt, the diamond, foul lines and the fence, in metres. With a
 *  park's `fence` the outfield follows it; without one, the generic FENCE arc. */
export function FieldBackground({ clipId, fence }: { clipId: string; fence?: FenceSlice[] | null }) {
  const base = BASE_DIST;
  const dirt = base * 1.6;
  const pts = fencePoints(fence);
  const outfield = pts
    ? `M 0 ${toY(0)} ${pts.map(([x, y]) => `L ${x} ${y}`).join(" ")} Z`
    : `M 0 ${toY(0)} L ${-FENCE * Math.SQRT1_2} ${toY(FENCE * Math.SQRT1_2)} ${arc(FENCE).replace("M", "L")} Z`;
  const wall = pts ? `M ${pts.map(([x, y]) => `${x} ${y}`).join(" L ")}` : arc(FENCE);
  const [lx, ly] = pts ? pts[0] : at(-45, FENCE);
  const [rx, ry] = pts ? pts[pts.length - 1] : at(45, FENCE);
  return (
    <g aria-hidden="true">
      <defs>
        <clipPath id={clipId}>
          <path d={outfield} />
        </clipPath>
      </defs>
      <path d={outfield} fill="var(--grass)" />
      {[20, 40, 60, 80, 100].map((r) => (
        <path key={r} d={arc(r)} fill="none" stroke="var(--grass-stripe)" strokeWidth={6} clipPath={`url(#${clipId})`} />
      ))}
      <path d={`M 0 ${toY(0)} L ${-dirt * Math.SQRT1_2} ${toY(dirt * Math.SQRT1_2)} ${arc(dirt).replace("M", "L")} Z`} fill="var(--dirt)" />
      <path d={`M 0 ${toY(0)} L ${-base * Math.SQRT1_2} ${toY(base * Math.SQRT1_2)} L 0 ${toY(base * Math.SQRT2)} L ${base * Math.SQRT1_2} ${toY(base * Math.SQRT1_2)} Z`}
        fill="var(--grass)" stroke="var(--chalk)" strokeWidth={0.6} />
      <path d={wall} fill="none" stroke="var(--line-strong)" strokeWidth={1.4} strokeLinejoin="round" />
      <line x1={0} y1={toY(0)} x2={lx} y2={ly} stroke="var(--chalk)" strokeWidth={0.6} />
      <line x1={0} y1={toY(0)} x2={rx} y2={ry} stroke="var(--chalk)" strokeWidth={0.6} />
      <rect x={-1.2} y={toY(1.2)} width={2.4} height={2.4} fill="var(--chalk)" transform={`rotate(45 0 ${toY(0)})`} />
    </g>
  );
}

export const OUTCOME_GROUPS = [
  { key: "out", label: "Out", color: "var(--out)", match: (o: string) => !["1B", "2B", "3B", "HR"].includes(o) },
  { key: "1B", label: "Single", color: "var(--you)", match: (o: string) => o === "1B" },
  { key: "xbh", label: "Double / triple", color: "var(--opp)", match: (o: string) => o === "2B" || o === "3B" },
  { key: "HR", label: "Home run", color: "var(--s3)", match: (o: string) => o === "HR" },
] as const;

export function groupOf(outcome: string) {
  return OUTCOME_GROUPS.find((g) => g.match(outcome)) ?? OUTCOME_GROUPS[0];
}

export function Marker({ group, x, y, r, active = false }: { group: string; x: number; y: number; r: number; active?: boolean }) {
  const g = OUTCOME_GROUPS.find((o) => o.key === group)!;
  const ring = { stroke: active ? "var(--ink)" : "var(--panel)", strokeWidth: active ? 1.1 : 0.6 };
  if (group === "out") {
    return (
      <circle
        cx={x}
        cy={y}
        r={r * 0.85}
        fill={active ? g.color : "none"}
        stroke={active ? "var(--ink)" : g.color}
        strokeWidth={active ? 1.1 : 0.9}
      />
    );
  }
  if (group === "xbh") {
    const s = r * 1.05;
    return <rect x={x - s} y={y - s} width={s * 2} height={s * 2} transform={`rotate(45 ${x} ${y})`} fill={g.color} {...ring} />;
  }
  if (group === "HR") {
    const s = r * 1.35;
    return <polygon points={`${x},${y - s} ${x + s * 0.95},${y + s * 0.7} ${x - s * 0.95},${y + s * 0.7}`} fill={g.color} {...ring} />;
  }
  return <circle cx={x} cy={y} r={r} fill={g.color} {...ring} />;
}

/** The outcome shapes as a legend; `inline` leaves out the wrapper for use inside another legend row. */
export function LegendShapes({ inline = false }: { inline?: boolean }) {
  const items = OUTCOME_GROUPS.map((g) => (
    <span key={g.key}>
      <svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true">
        <Marker group={g.key} x={0} y={0} r={4} />
      </svg>
      {g.label}
    </span>
  ));
  return inline ? <>{items}</> : <div className="legend" aria-label="Legend">{items}</div>;
}

export function SprayChart({
  points,
  label = "Spray chart",
  fence,
  selectedEvent,
  onSelectEvent,
  oddsLabel = "xBA",
}: {
  points: SprayPoint[];
  label?: string;
  /** What the tooltip calls a point's `xba`: the lab's is contact odds, a game's also knows where it landed. */
  oddsLabel?: string;
  /** One park's fence; charts that mix parks leave it out and get the generic arc. */
  fence?: FenceSlice[] | null;
  selectedEvent?: number | null;
  onSelectEvent?: (eventNum: number) => void;
}) {
  const clipId = useId();
  const [hover, setHover] = useState<number | null>(null);
  const pts = points
    .map((p, i) => ({ ...sprayXY(p), raw: p, i }))
    .filter((p) => p.x != null && p.z != null);
  const width = VIEW.maxX - VIEW.minX;
  const activePoint =
    hover != null
      ? pts.find((p) => p.i === hover) ?? null
      : selectedEvent != null
      ? pts.find((p) => p.raw.event_num === selectedEvent) ?? null
      : null;
  const hp = activePoint ? sprayXY(activePoint.raw) : null;

  return (
    <figure style={{ margin: 0, position: "relative" }}>
      <svg className="spray" viewBox={`${VIEW.minX} 0 ${width} ${VIEW.maxZ + 4}`} role="img" aria-label={`${label}: ${pts.length} balls in play`}>
        <FieldBackground clipId={clipId} fence={fence} />
        {activePoint && (
          <line
            x1={0}
            y1={toY(0)}
            x2={activePoint.x!}
            y2={toY(activePoint.z!)}
            stroke={groupOf(activePoint.outcome).color}
            strokeWidth={0.9}
            strokeDasharray="2 1.5"
            opacity={0.85}
          />
        )}
        {pts.map((p) => {
          const g = groupOf(p.outcome).key;
          const isSelected = selectedEvent != null && p.raw.event_num === selectedEvent;
          const isHovered = hover === p.i;
          return (
            <g
              key={p.i}
              onMouseEnter={() => setHover(p.i)}
              onMouseLeave={() => setHover(null)}
              onClick={() => onSelectEvent?.(p.raw.event_num)}
              style={{ cursor: onSelectEvent ? "pointer" : "default" }}
            >
              <circle cx={p.x!} cy={toY(p.z!)} r={4.5} fill="transparent" />
              <Marker
                group={g}
                x={p.x!}
                y={toY(p.z!)}
                r={isHovered || isSelected ? 2.8 : 1.9}
                active={isHovered || isSelected}
              />
            </g>
          );
        })}
      </svg>
      {activePoint && hp && (
        <div
          className="chart-tip"
          style={{
            position: "absolute",
            left: `${((activePoint.x! - VIEW.minX) / width) * 100}%`,
            top: `${(toY(activePoint.z!) / (VIEW.maxZ + 4)) * 100}%`,
            transform: "translate(-50%, calc(-100% - 10px))",
            pointerEvents: "none",
            whiteSpace: "nowrap",
            zIndex: 3,
          }}
        >
          <div className="tip-title">
            {activePoint.raw.inning != null ? `${halfInning(activePoint.raw.inning, activePoint.raw.half ?? 0)} ` : ""}
            {hp.char}
            {activePoint.raw.pitcher_char ? ` vs ${activePoint.raw.pitcher_char}` : ""}: {activePoint.raw.label ?? OUTCOME_LABEL[hp.outcome] ?? hp.outcome}
            {activePoint.raw.runs_on_play ? ` (${activePoint.raw.runs_on_play} R)` : ""}
          </div>
          {activePoint.raw.contact_type ?? "—"} contact · {activePoint.raw.swing_type ?? "—"} swing
          {hp.power != null ? ` · power ${Math.round(hp.power)}` : ""}
          {activePoint.raw.launch_angle != null ? ` · ${Math.round(activePoint.raw.launch_angle)}°` : ""}
          {activePoint.raw.distance != null ? ` · ${feet(activePoint.raw.distance)}` : ""}
          {activePoint.raw.xba != null ? ` · ${oddsLabel} ${pct(activePoint.raw.xba)}` : ""}
          {activePoint.raw.wpa_home != null ? ` · WPA ${signed(Math.round((activePoint.raw.wpa_mine ?? activePoint.raw.wpa_home) * 100))}%` : ""}
        </div>
      )}
      <LegendShapes />
    </figure>
  );
}
