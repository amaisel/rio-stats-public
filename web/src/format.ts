import type { HitStreak } from "./api";

/** Baseball-style rate: .333, 1.067 */
export function rate(v: number | null | undefined): string {
  if (v == null) return "—";
  const s = v.toFixed(3);
  return v < 1 && v >= 0 ? s.slice(1) : s;
}

export function pct(v: number | null | undefined, digits = 0): string {
  return v == null ? "—" : `${(v * 100).toFixed(digits)}%`;
}

/** A chance as a percent, "<1%" rather than "0%" when it is small. */
export function chance(v: number | null | undefined): string {
  return v == null ? "—" : v > 0 && v < 0.005 ? "<1%" : pct(v);
}

/** Why a streak is Hot or Cold: how likely it is at the character's own per-game hit rate. */
export function streakNote(s: HitStreak): string {
  return `${s.cold ? `No hit in ${s.hitless}` : `A hit in ${s.current}`} games in a row. With a hit in about ` +
    `${pct(s.rate)} of games, that happens ${chance(s.cold ? s.cold_odds : s.hot_odds)} of the time.`;
}

/** Feet per metre. Rio's field and every stat are in metres; the dashboard shows feet. */
export const FT_PER_M = 3.28084;

/** A distance in metres, shown in feet: "312 ft". */
export function feet(m: number | null | undefined): string {
  return m == null ? "—" : `${Math.round(m * FT_PER_M)} ft`;
}

export function num(v: number | null | undefined, digits = 2): string {
  return v == null ? "—" : v.toFixed(digits);
}

/** Outs → innings pitched in baseball notation (14 outs → 4.2). */
export function ip(outs: number): string {
  return `${Math.floor(outs / 3)}.${outs % 3}`;
}

export function shortDate(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function dateTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function signed(v: number): string {
  return v > 0 ? `+${v}` : `${v}`;
}

export const OUTCOME_LABEL: Record<string, string> = {
  "1B": "Single", "2B": "Double", "3B": "Triple", HR: "Home run", BB: "Walk", HBP: "Hit by pitch",
  K: "Strikeout", OUT: "Out", SF: "Sac fly", SH: "Sac bunt", ROE: "Reached on error", FC: "Fielder's choice",
};

/** Win probability added as signed wins: +0.24, −0.07. */
export function wpa(v: number | null | undefined): string {
  if (v == null) return "—";
  const s = Math.abs(v).toFixed(2);
  return v > 0.004 ? `+${s}` : v < -0.004 ? `−${s}` : s;
}

/** A records-book value in its record's format. */
export function recordValue(v: number | null | undefined, format: string): string {
  if (v == null) return "—";
  if (format === "pct") return `${Math.round(v * 100)}%`;
  if (format === "comeback") return `from ${Math.round(v * 100)}%`;
  if (format === "odds") return v < 0.0001 ? "under 1 in 10,000" : v > 0.5 ? `${Math.round(v * 100)}%` : `1 in ${Math.round(1 / v).toLocaleString("en-US")}`;
  if (format === "wpa") return wpa(v);
  if (format === "dist") return feet(v);
  if (format === "dec") return String(Number(v.toFixed(2)));
  return String(v);
}

/** "Top 5" / "Bot 7" */
export function halfInning(inning: number, half: number): string {
  return `${half === 0 ? "Top" : "Bot"} ${inning}`;
}

/** Odds as "1 in 13"; better than even reads as a percentage. */
export function oneIn(p: number | null | undefined): string {
  if (p == null || p <= 0) return "—";
  if (p > 0.5) return `${Math.round(p * 100)}%`;
  return `1 in ${Math.round(1 / p)}`;
}

export const TIER_LABEL: Record<string, string> = {
  expected: "Expected", toss_up: "Toss-up", unlikely: "Unlikely", long_odds: "Long odds",
};

export const KIND_LABEL: Record<string, string> = {
  lucky: "Lucky", robbed: "Robbed", long_shot: "Long shot", fooled: "Fooled", swing: "Big swing", walk_off: "Walk-off",
};

/** Runs above or below average, signed: +1.4, −0.6, 0.0. */
export function runs(v: number | null | undefined, digits = 1): string {
  if (v == null) return "—";
  const s = Math.abs(v).toFixed(digits);
  if (Number(s) === 0) return (0).toFixed(digits);
  return v > 0 ? `+${s}` : `−${s}`;
}
