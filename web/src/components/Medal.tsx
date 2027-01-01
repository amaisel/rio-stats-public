import type { AchievementKind } from "../api";

/** Short marks for each achievement, drawn inside the medal. */
const MARK: Record<string, string> = {
  cycle: "CYC", multi_hr: "2HR", three_hr: "3HR", four_hit: "4H", five_rbi: "5RBI", grand_slam: "GS",
  star_hr: "★HR", back_to_back: "B2B", walk_off: "WO", walk_off_hr: "WOH", clutch: "CL", big_inning: "5R",
  comeback: "CB", blowout: "7+", extra_win: "XI", k_side: "KKK", immaculate: "9P", seven_k: "7K",
  complete_game: "CG", shutout: "SO", no_hitter: "NH", perfect_game: "PG", hat_trick: "3K", blown_lead: "BL",
  mercy: "MR", lucky_break: "LKY", long_shot: "LNG", robbery: "ROB",
};

// A 24-point seal: alternating outer radii give the scalloped edge of a patch.
const SEAL = Array.from({ length: 48 }, (_, i) => {
  const a = (i / 48) * Math.PI * 2;
  const r = i % 2 ? 21 : 23;
  return `${(24 + r * Math.sin(a)).toFixed(2)},${(24 - r * Math.cos(a)).toFixed(2)}`;
}).join(" ");

export function Medal({ code, kind, earned = true, size = 48, title }: {
  code: string;
  kind?: AchievementKind;
  earned?: boolean;
  size?: number;
  title?: string;
}) {
  const mark = MARK[code] ?? code.slice(0, 3).toUpperCase();
  const font = mark.length <= 2 ? 15 : mark.length === 3 ? 12.5 : 10;
  const cls = `medal${earned ? " earned" : " locked"}${kind === "dubious" ? " dubious" : ""}`;
  return (
    <svg className={cls} width={size} height={size} viewBox="0 0 48 48" role="img" aria-label={title ?? mark}>
      {title && <title>{title}</title>}
      <polygon points={SEAL} className="medal-seal" />
      <circle cx="24" cy="24" r="16.5" className="medal-ring" />
      <text x="24" y="24" dy="0.36em" textAnchor="middle" className="medal-mark" style={{ fontSize: font }}>{mark}</text>
    </svg>
  );
}
