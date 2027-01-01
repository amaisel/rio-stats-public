import type { BattingLine } from "./api";

/** One minimum-sample rule for the whole dashboard. Below these, a row folds away behind
 *  "Show N more", and a section about one character says there isn't enough to break down,
 *  so a 2-PA 1.000 average never sits next to a 100-PA hitter at the same weight. */

/** Plate appearances for a hitter's card or table row. */
export const MIN_PA = 20;
/** Plate appearances for one batter-vs-pitcher matchup. */
export const MIN_MATCHUP_PA = 5;
/** Outs for a pitcher's row, and for breaking one pitcher down (9 innings). */
export const MIN_OUTS = 27;
/** Batters faced at a position for a fielding row. */
export const MIN_FIELD_BATTERS = 40;
/** Balls fielded before a fielder can be called the best glove. */
export const MIN_FIELD_BALLS = 20;

/** Split rows into the ones shown by default and the count folded away. */
export function splitSample<T>(rows: T[], big: (r: T) => boolean): { kept: T[]; folded: number } {
  const kept = rows.filter(big);
  return { kept, folded: rows.length - kept.length };
}

/** Walks and hit-by-pitches are off in Rio games so far, and with none OBP is AVG give or
 *  take a sac fly (sometimes a point below it), so slash lines drop it until one happens. */
export function hasWalks(lines: (Pick<BattingLine, "BB" | "HBP"> | null | undefined)[]): boolean {
  return lines.some((b) => b != null && (b.BB ?? 0) + (b.HBP ?? 0) > 0);
}
