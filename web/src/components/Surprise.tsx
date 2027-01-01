import type { OddsKind, Play, PlayOdds } from "../api";
import { KIND_LABEL, TIER_LABEL, oneIn } from "../format";

export const KIND_COLOR: Record<OddsKind, string> = {
  lucky: "var(--k-lucky)", robbed: "var(--k-robbed)", long_shot: "var(--k-long)", fooled: "var(--k-fooled)",
};

export const KIND_ORDER: OddsKind[] = ["lucky", "robbed", "long_shot", "fooled"];

/** Each kind's shape, so a surprise never reads by color alone: a star for luck, a
 *  cross for a robbery, a triangle for a long shot, a square for a rare strikeout. */
export function KindShape({ kind, x = 0, y = 0, r = 6, fill, stroke, strokeWidth = 0 }: {
  kind: OddsKind | null; x?: number; y?: number; r?: number; fill?: string; stroke?: string; strokeWidth?: number;
}) {
  const color = fill ?? (kind ? KIND_COLOR[kind] : "none");
  const common = { fill: color, stroke, strokeWidth, strokeLinejoin: "round" as const };
  if (kind === "lucky") {
    const pts = Array.from({ length: 10 }, (_, i) => {
      const a = (Math.PI / 5) * i - Math.PI / 2;
      const rr = i % 2 ? r * 0.5 : r * 1.15;
      return `${(x + rr * Math.cos(a)).toFixed(2)},${(y + rr * Math.sin(a)).toFixed(2)}`;
    }).join(" ");
    return <polygon points={pts} {...common} />;
  }
  if (kind === "robbed") {
    const a = r * 0.95, w = r * 0.42;
    const d = `M ${x - a} ${y - a + w} L ${x - a + w} ${y - a} L ${x} ${y - w} L ${x + a - w} ${y - a} L ${x + a} ${y - a + w} `
      + `L ${x + w} ${y} L ${x + a} ${y + a - w} L ${x + a - w} ${y + a} L ${x} ${y + w} L ${x - a + w} ${y + a} `
      + `L ${x - a} ${y + a - w} L ${x - w} ${y} Z`;
    return <path d={d} {...common} />;
  }
  if (kind === "long_shot") {
    const s = r * 1.2;
    return <polygon points={`${x},${y - s} ${x + s * 0.95},${y + s * 0.7} ${x - s * 0.95},${y + s * 0.7}`} {...common} />;
  }
  if (kind === "fooled") return <rect x={x - r * 0.85} y={y - r * 0.85} width={r * 1.7} height={r * 1.7} rx={1.5} {...common} />;
  return <circle cx={x} cy={y} r={r * 0.6} fill="none" stroke={stroke ?? "var(--out)"} strokeWidth={1.4} />;
}

/** A sticker: the kind's shape and name, with the odds. */
export function OddsBadge({ kind, p, size = "sm" }: { kind: OddsKind; p?: number | null; size?: "sm" | "lg" }) {
  const r = size === "lg" ? 7 : 5;
  return (
    <span className={`odds-badge odds-${kind} odds-${size}`}>
      <svg width={r * 2.6} height={r * 2.6} viewBox={`${-r * 1.3} ${-r * 1.3} ${r * 2.6} ${r * 2.6}`} aria-hidden="true">
        <KindShape kind={kind} r={r} fill="currentColor" />
      </svg>
      {KIND_LABEL[kind]}{p != null && <span className="odds-badge-n">{oneIn(p)}</span>}
    </span>
  );
}

/** What a play's odds come to: its kind's sticker when it was called out, else its tier
 *  in words, else a note that too few community balls are like it to say. */
export function OddsTag({ odds, size = "sm" }: { odds: PlayOdds; size?: "sm" | "lg" }) {
  if (odds.kind) return <OddsBadge kind={odds.kind} size={size} />;
  if (odds.tier) return <span className={`odds-badge odds-plain odds-tier-${odds.tier} odds-${size}`}>{TIER_LABEL[odds.tier]}</span>;
  if (odds.xba != null && !odds.trusted) {
    return (
      <span className={`odds-badge odds-thin odds-${size}`} title={`Only ${odds.cell_n} community balls like it`}>
        Thin data
      </span>
    );
  }
  return null;
}

const HIT_OUTCOMES = new Set(["1B", "2B", "3B", "HR"]);
const AIR_OUTS = new Set(["Flyout", "Lineout", "Pop out"]);

const EXTRA_BASE_ODDS: Record<string, string> = {
  "2B": "to go for extra bases", "3B": "to go for three or more bases", HR: "to go for a homer",
};

/** A play's odds in words: "1 in 11 to go for three or more bases". An extra-base hit's
 *  `p` is the chance of that many bases or more, not the hit chance shown beside it. */
export function oddsNote(p: Play): string {
  const about = EXTRA_BASE_ODDS[p.outcome];
  return about ? `${oneIn(p.odds?.p)} ${about}` : oneIn(p.odds?.p);
}

/** How a ball in play ended, read after its hit chance: "…and it fell in", "…and it was
 *  caught", "…and Mario was thrown out". "Anyway" and "somehow" when it went the less
 *  likely way. Bunt outs read by their label, as grounders or pop-ups. */
export function ballVerdict(p: Play): string {
  const xba = p.odds?.xba;
  const label = p.how?.label;
  if (p.outcome === "HR") return p.homer?.label === "Inside-the-park" ? `…and ${p.batter} came all the way around` : "…and it left the yard";
  if (p.outcome === "3B") return "…and it went for a triple";
  if (p.outcome === "2B") return "…and it went for a double";
  if (HIT_OUTCOMES.has(p.outcome)) return xba != null && xba < 0.5 ? "…and it fell in anyway" : "…and it fell in";
  if (p.outcome === "ROE") return "…and the defense misplayed it";
  if (p.outcome === "FC") return "…and they got a runner instead";
  const somehow = xba != null && xba >= 0.5 ? "somehow " : "";
  if (p.outcome === "SF") return `…and ${somehow}it was caught, deep enough to score a run`;
  if (label === "Double play" || label === "Triple play") {
    return `…and ${somehow}they turned ${label === "Double play" ? "two" : "three"}`;
  }
  if (label === "Foul out") return `…and ${somehow}it was caught in foul ground`;
  if (label && AIR_OUTS.has(label)) return `…and ${somehow}it was caught`;
  if (label === "Groundout" || p.how?.text?.startsWith("was thrown out")) return `…and ${somehow}${p.batter} was thrown out`;
  return `…and ${somehow}${p.batter} was out`;
}
