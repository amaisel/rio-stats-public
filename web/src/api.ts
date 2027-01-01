import { useEffect, useState } from "react";
import { fetchDemo } from "./staticDemo";

export type Side = "away" | "home";
export type Result = "W" | "L" | "T" | null;
/** Whose stats: the side you played, the side you played against, or everyone. */
export type Whose = "mine" | "opp" | "all";

export interface GameSummary {
  game_id: number;
  date: string | null;
  stadium: string;
  away_player: string;
  home_player: string;
  away_score: number;
  home_score: number;
  innings_played: number;
  innings_selected: number;
  quitter: Side | null;
  tag_set_id: number | null;
  my_side: Side | null;
  opponent: string | null;
  my_score: number | null;
  opp_score: number | null;
  result: Result;
  /** On /api/games rows. */
  headline?: string | null;
  excitement?: Excitement | null;
}

export interface Excitement {
  /** Every swing in win probability, added up. */
  value: number;
  /** `value` adjusted to a 5-inning game; the label, level and rankings use this. */
  adjusted: number;
  label: string;
  /** 0 (the lowest label) to 4. */
  level: number;
}

export interface BattingLine {
  PA: number; AB: number; H: number; "1B": number; "2B": number; "3B": number; HR: number;
  BB: number; HBP: number; K: number; SF: number; SH: number;
  AVG: number | null; OBP: number | null; SLG: number | null; OPS: number | null; ISO: number | null;
  BABIP: number | null; K_pct: number | null; BB_pct: number | null; wOBA: number | null;
  /** Home runs per plate appearance. */
  AB_HR?: number | null;
  wRC_plus?: number | null; xBA?: number | null; xSLG?: number | null;
}

export interface PitchingLine {
  outs: number; R: number; ER: number; H: number; BB: number; K: number; HR: number; pitches: number;
  IP: number; ERA: number | null; ERA_g: number | null; WHIP: number | null; K9: number | null;
  FIP: number | null; pitches_per_out: number | null;
  BF?: number; HBP?: number; BB9?: number | null; HR9?: number | null; RA9?: number | null;
  K_pct?: number | null; BB_pct?: number | null; K_BB_pct?: number | null; BABIP?: number | null; LOB_pct?: number | null;
}

export interface BoxEntry {
  char: string;
  roster_loc: number;
  captain: boolean;
  rbi: number;
  batting: BattingLine;
  pitching?: PitchingLine;
}

/** One event of a plate appearance: a pitch, or a pickoff throw (result "Pickoff"). */
export interface PitchEvent {
  balls: number;
  strikes: number;
  /** "Ball", "Strike", "Foul", "Pickoff", or the PA outcome on the last one. */
  result: string;
  pitch_type: string | null;
  /** Perfect or Slider on a charge, N/A on other pitches; null on a pickoff throw. */
  charge_type: string | null;
  star_pitch: boolean;
  /** How the batter swung. A pitch the bat missed still has this, from the event. */
  swing_type: string | null;
  /** Null on a pickoff throw (and on games parsed before every pitch kept its zone). */
  in_zone: boolean | null;
  /** The pitch's name as the pitching breakdown uses it ("Slider", "Star curve"). */
  pitch?: string | null;
}

export interface PlayContact {
  contact_type: string | null;
  swing_type: string | null;
  ball_power: number | null;
  launch_angle: number | null;
  distance: number | null;
}

export type BallType = "ground ball" | "line drive" | "fly ball" | "pop-up";

/** How a plate appearance ended, in baseball words (batted.py). */
export interface PlayHow {
  /** Batted-ball type settled by the play (a ball caught on the fly wasn't a grounder): for words. */
  type: BallType | null;
  /** Type from the ball's flight alone: for rates by type. */
  flight: BallType | null;
  bunt: boolean;
  /** Position of the fielder who first played the ball ("SS", "CF"). */
  fielder: string | null;
  /** Where a hit went: left, left-center, center, right-center, right. */
  direction: string | null;
  catch: "sliding" | "leaping" | null;
  /** "Flyout", "Groundout", "Double play", "Single", "Strikeout". */
  label: string;
  /** Reads after the batter's name: "flied out to center", "singled on a line drive to left". */
  text: string | null;
}

/** Game state just before or just after a plate appearance. */
export interface PlayState {
  outs: number;
  bases: number;
  runners: Partial<Record<"1B" | "2B" | "3B", string>>;
  score: [number, number];
  home_wp: number;
}

export interface RunnerMove {
  char: string;
  from: number;
  to: number | "home" | "out";
}

export interface Play {
  event_num: number;
  inning: number;
  half: 0 | 1;
  batting_team: Side;
  batter: string;
  pitcher: string;
  /** 0–8, the spot in the batting order. */
  batter_roster_loc: number | null;
  outcome: string;
  runs: number;
  rbi: number;
  score_after: [number, number];
  wpa_home: number;
  wpa_mine: number | null;
  /** Single-versus-out swing in this state, divided by the first pitch of a game. Null without baselines. */
  li: number | null;
  before: PlayState;
  after: PlayState;
  moves: RunnerMove[];
  /** Steals and caught stealing during the at-bat, before its last pitch. */
  steals: { char: string; from_base: string; to_base: number; caught: boolean }[];
  /** A stand-in PA Rio never logged: no pitches, its text says so. */
  inferred?: boolean;
  /** Pitches thrown; pickoff throws in pitch_seq don't count. */
  pitches: number;
  pitch_seq: PitchEvent[];
  contact: PlayContact | null;
  how: PlayHow;
  /** How likely the outcome was (null without baselines, or nothing to go on). */
  odds: PlayOdds | null;
  /** A homer's flight against the parks' fences (null without fence tables). */
  homer?: Homer | null;
  description: string;
}

export type OddsKind = "lucky" | "robbed" | "long_shot" | "fooled";

/** A trusted ball's odds in words, by the chance of what happened: at least 1 in 2,
 *  1 in 2 to 1 in 4, 1 in 4 to 1 in 10, 1 in 10 or longer (where a kind calls it out). */
export type OddsTier = "expected" | "toss_up" | "unlikely" | "long_odds";

export interface Callout { kind: OddsKind; label: string; p: number; why: string }

/** The other way a play could have gone: a lucky hit caught, a robbed ball falling in. */
export interface WhatIf { outcome: string; runs: number; home_wp: number }

export interface PlayOdds {
  /** Community hit rate for balls hit like this one. */
  xba: number | null;
  /** Community balls like this one; under 20 is too few to trust. */
  cell_n: number;
  trusted: boolean;
  /** How likely what happened was: for a hit, that many bases or more; for a
   *  strikeout, the batter's rate per trip. */
  p: number;
  /** A trusted ball's odds in words; null for thin data and strikeouts. */
  tier: OddsTier | null;
  /** Set when it was a 1-in-10 shot or longer. */
  kind: OddsKind | null;
  label: string | null;
  /** How a lucky single fell in. */
  style: "bloop" | "seeing-eye" | null;
  why: string | null;
  callouts: Callout[];
  alt: WhatIf | null;
  /** Expected win probability the ball was to add over every way balls like it end (home's view). */
  x_wpa_home: number | null;
  /** How far apart the play and its what-if leave the game (or |WPA| with no what-if). */
  stakes: number | null;
  /** -ln(p) × stakes: ranks plays for the spotlight. */
  score: number | null;
}

export interface SprayPoint {
  game_id?: number;
  event_num: number;
  inning?: number;
  half?: 0 | 1;
  char?: string;
  batter_char?: string;
  pitcher_char?: string;
  batting_team?: Side;
  x?: number | null;
  z?: number | null;
  landing_x?: number | null;
  /** Height where Rio logged the stop, in metres. A homer is usually still in the air. */
  landing_y?: number | null;
  landing_z?: number | null;
  /** Metres per frame, the speed the ball left the plate. */
  velocity_x?: number | null;
  velocity_y?: number | null;
  velocity_z?: number | null;
  outcome?: string;
  pa_outcome?: string;
  /** "Flyout", "Groundout", "Single" (batted.py). */
  label?: string | null;
  bb_type?: BallType | null;
  runs_on_play?: number;
  contact_type: string | null;
  swing_type: string | null;
  power?: number | null;
  ball_power?: number | null;
  launch_angle?: number | null;
  distance?: number | null;
  max_height?: number | null;
  /** Max height (hitting lab rows; game detail uses max_height). */
  height?: number | null;
  hang_time?: number | null;
  /** Hitting lab rows: a bunt (no swing), left out of the launch fan and the bands. */
  bunt?: boolean;
  contact_quality?: number | null;
  xba?: number | null;
  wpa_home?: number;
  wpa_mine?: number | null;
}

export interface Baseline {
  label: string;
  games: number;
  weights?: string;
  /** Who the game was against: your games are measured against games with the same kind of opponent. */
  opponent?: "cpu" | "human";
  /** Runs an inning starts out worth: the pool's, your games' (`label`: "your games vs CPU"), and the blend
   *  win probability uses. Null when you have no games against this kind of opponent yet. */
  scoring?: { pool: number; yours: number; halves: number; used: number; label: string } | null;
}

/** One spray slice of a park's fence, in metres; `deg` is the slice's left edge off the CF line. */
export interface FenceSlice { deg: number; lo: number | null; hi: number | null; est: number; n_hr: number; n_in: number; borrowed: boolean }

export interface Homer {
  /** Ground-level carry in metres, at least as far as where Rio logged it landing. */
  distance: number;
  impact: number;
  spray: number;
  fence: number | null;
  /** Null without this park's fence, and for an inside-the-park homer. */
  margin: number | null;
  label: "No-doubter" | "Wall-scraper" | "Inside-the-park" | null;
  gone_in: number;
  parks: number;
}

export interface WpaLine {
  char: string;
  team: Side;
  wpa: number;
  pa?: number;
  bf?: number;
  events?: number;
}

/** A steal, caught stealing or pickoff that moved win probability outside a plate
 *  appearance. The runners split its WPA; the pitcher is charged with it. */
export interface BaserunningEvent {
  kind: "baserunning";
  event_num: number;
  inning: number;
  half: 0 | 1;
  batting_team: Side;
  batter: string;
  pitcher: string;
  runs: number;
  pickoff: boolean;
  runners: { char: string; from: number; to: number | "home" | "out"; stole: boolean; text: string }[];
  text: string;
  wpa_home: number;
  wpa_mine: number | null;
}

/** A quit game's jump from where its last event left it to the result, credited to nobody. */
export interface QuitStep { team: Side; from: number; to: number; wpa_home: number }

export interface InningHalf {
  inning: number;
  half: 0 | 1;
  batting_team: Side;
  runs: number;
  hits: number;
  pa: number;
  pitchers: string[];
  score_before: [number, number];
  score_after: [number, number];
  home_wp_before: number;
  home_wp_after: number;
}

export interface ScorecardCell {
  event_num: number;
  inning: number;
  half: 0 | 1;
  outcome: string;
  runs: number;
  rbi: number;
  /** Null without a run distribution to separate a single from an out. */
  li: number | null;
  pitches: number;
  description: string;
}

export interface ScorecardTeam {
  turns: number;
  rows: {
    roster_loc: number;
    char: string;
    captain: boolean;
    superstar: boolean;
    turns: (ScorecardCell | null)[];
  }[];
}

export interface PitchingStint {
  team: Side;
  pitcher: string;
  start_inning: number;
  end_inning: number;
  pitches: number;
  start_stamina: number | null;
  end_stamina: number | null;
  runs: number;
  hits: number;
  k: number;
}

export interface StarBank {
  inning: number;
  away: number | null;
  home: number | null;
  star_chances: number;
}

export interface GameDetail {
  game: GameSummary;
  linescore: Record<Side, { player: string; innings: number[]; R: number; H: number }>;
  box: Record<Side, BoxEntry[]>;
  wp: { event_num: number | null; inning: number; half: number; home_wp: number }[];
  top_plays: Play[];
  plays: Play[];
  baserunning: BaserunningEvent[];
  quit: QuitStep | null;
  wpa_leaders: { batters: WpaLine[]; pitchers: WpaLine[]; baserunners: WpaLine[] };
  contacts: SprayPoint[];
  innings: InningHalf[];
  scorecard: Record<Side, ScorecardTeam>;
  /** Pitcher stints and the star bank at the end of each inning. */
  mound: { stints: PitchingStint[]; stars: StarBank[] };
  /** One sentence: first-pitch at-bats, and the pitches the bat met. */
  pitch_line: string | null;
  baseline: Baseline;
  /** This park's fence (null until `rio baselines` builds the tables). */
  fence: FenceSlice[] | null;
  story: GameStory;
  /** Each side's defense: hits saved and fielding runs, credited to the first fielder. */
  fielding: GameFielding;
}

export interface CharSummary {
  char: string;
  games: number;
  batting: BattingLine;
  wOBA_regressed: number | null;
  /** Pulled toward the league (your games) until ~100 PA / ~20 IP. */
  regressed: { AVG: number | null; OBP: number | null; wOBA: number | null; wRC_plus: number | null; ERA: number | null;
               HR_rate: number | null };
  /** The league these are measured against: every PA in your games, both teams, by kind of opponent. */
  lg: { wOBA: number | null; OBP: number | null; HR_rate: number | null; ERA: number | null };
  park_factor: number;
  pitching: PitchingLine | null;
  wpa: { batting: number; pitching: number; baserunning: number };
  /** This character across community games. */
  league: { batting: BattingLine; pitching: PitchingLine } | null;
  /** Last few games, oldest first (character lists only). */
  form?: FormGame[];
  /** Fielding runs summed over every position (character lists only; null if never credited). */
  fielding_runs?: number | null;
}

export interface FormGame {
  game_id: number; date: string | null; AB: number; H: number; HR: number; RBI: number; K: number;
  outs: number; ER: number; pK: number;
}

export interface CharSplit {
  situation: string;
  PA: number;
  AB: number;
  H: number;
  XBH: number;
  HR: number;
  K: number;
  BB: number;
  RBI: number;
  AVG: number | null;
  OBP: number | null;
  SLG: number | null;
  OPS: number | null;
}

export interface CharMatchup {
  pitcher: string;
  PA: number;
  AB: number;
  H: number;
  XBH: number;
  HR: number;
  K: number;
  BB: number;
  RBI: number;
  AVG: number | null;
  OBP: number | null;
  SLG: number | null;
  OPS: number | null;
}

export interface CharDetail extends CharSummary {
  trend: { game_id: number; date: string; team: Side; PA: number; AB: number; H: number; HR: number; K: number; wOBA: number | null; OPS: number | null }[];
  contacts: SprayPoint[];
  splits?: CharSplit[];
  matchups?: CharMatchup[];
  /** One row per position played. */
  fielding?: FieldingRow[];
}

/** Fielding totals for a character at a position (fielding.tally); runs are above an average fielder. */
export interface FieldingTally {
  batters: number;
  balls: number;
  hits_saved: number | null;
  range_runs: number;
  arm_runs: number;
  arm_chances: number;
  kills: number;
  dp_runs: number;
  dp_chances: number;
  dps: number;
  errors: number;
  input: number;
  chem: number;
  misplays: number;
  stuns: number;
}

/** A tally rated (fielding.rate): fielding runs per 100 batters at the position, and pulled toward a prior. */
export interface FieldingRating extends FieldingTally {
  runs: number;
  per100: number | null;
  range_per100: number | null;
  arm_per_chance: number | null;
  dp_per100: number | null;
  errors_per100: number | null;
  regressed: { per100: number | null; range_per100: number | null; arm_per_chance: number | null;
               dp_per100: number | null; errors_per100: number | null };
}

export interface FieldingRow extends FieldingRating {
  char: string;
  pos: string;
  /** The same character at the same position in community games (null without the table). */
  community: FieldingRating | null;
}

/** Which optional columns have anything in them: arm and double-play credit, and the
 *  community rating, need tables rio baselines builds; until then every row is blank. */
export function fieldingHas(rows: FieldingRating[], community: boolean) {
  return { arm: rows.some((r) => r.arm_chances > 0), dp: rows.some((r) => r.dp_chances > 0), community };
}

export interface FieldingData {
  rows: FieldingRow[];
  notes: LabNote[];
  community: Record<string, Record<string, FieldingRating>>;
  positions: string[];
  k: { batters: number; arm: number; balls: number };
  min_batters: number;
  baseline: string | null;
}

export interface FieldingTeam {
  balls: number; hits_saved: number; range_runs: number; arm_runs: number; dp_runs: number; runs: number;
  errors: number; misplays?: number; kills?: number; dps?: number;
}

export interface FieldingPlay {
  event_num: number;
  team: Side;
  char: string;
  pos: string;
  kind: "range" | "arm" | "dp";
  runs: number;
  hits_saved: number | null;
  kill: boolean | null;
  turned: boolean | null;
  error: string | null;
  misplay: string | null;
  inning: number;
  half: number;
  description: string;
}

export interface GameFielding {
  teams: Record<Side, FieldingTeam>;
  fielders: (FieldingTally & { team: Side; char: string; pos: string; runs: number })[];
  best_play: FieldingPlay | null;
  worst_play: FieldingPlay | null;
}

export interface Rates {
  n: number;
  hits?: number;
  hit_rate: number | null;
  xbh_rate: number | null;
  /** Hits by type; outs are n minus their sum. */
  outcomes?: Record<"1B" | "2B" | "3B" | "HR", number>;
  avg_distance: number | null;
  avg_power: number | null;
  /** Balls with contact odds (no bunts). */
  odds_n?: number;
  /** Contact odds: community hit rate for balls struck like these (mean over those balls). */
  xba?: number | null;
  x_hits?: number | null;
  /** Hits on those balls minus x_hits. Not luck: see Hitting.luck. */
  vs_odds?: number | null;
}

/** A launch-angle (degrees) or ball-power band; null = open-ended. */
export interface Band extends Rates {
  lo: number | null;
  hi: number | null;
  /** Launch-angle bands: part of the launch window, where balls fall in well above the overall rate. */
  window?: boolean;
}

export interface LabNote { key: string; stat: string; caption: string; text: string }

export interface PitchRates {
  n: number;
  /** Of `n`, how many ended the plate appearance. Hit rate is hits / ended. */
  ended: number;
  hits: number;
  hr: number;
  hit_rate: number | null;
  outcomes: { "1B": number; "2B": number; "3B": number; HR: number };
  avg_speed: number | null;
}

export interface PitchMix {
  types: (PitchRates & {
    pitch_type: string;
    in_zone: number;
    out_zone: number;
    stars: number;
    charges: (PitchRates & { charge_type: string })[];
  })[];
  stars: number;
  first_pitch: { pa: number; ended: number };
}

export interface BatPoint {
  game_id: number;
  event_num: number;
  char: string;
  outcome: string;
  label: string | null;
  push_pull: string | null;
  batting_hand: string | null;
  bat_x: number | null;
  bat_z: number | null;
  x: number | null;
  z: number | null;
  bunt: boolean;
  /** Where on the bat, -100..100: 0 the sweet spot, positive toward the hands (batted.bat_spot). */
  spot: number | null;
  /** Rio's contact grade as a stretch of the bat (batted.bat_zone). */
  zone: "sour_end" | "nice_end" | "sweet" | "nice_hands" | "sour_hands" | null;
}

export interface ParkLine {
  stadium: string;
  g: number;
  w: number;
  l: number;
  t: number;
  scored: number;
  allowed: number;
  bip: number;
  hr: number;
  hr_rate: number | null;
  flies: number;
  fly_distance: number | null;
  factor: number | null;
}

export interface ParkTour {
  label: string | null;
  parks: ParkLine[];
  unplayed: { stadium: string; factor: number }[];
}

export interface LineupSlot {
  slot: number;
  place: number;
  name: string;
  pa: number;
  h: number;
  hr: number;
  rbi: number;
  chars: { char: string; pa: number; h: number; hr: number; rbi: number }[];
}

export interface Hitting {
  contact_mix: (Rates & { contact_type: string | null })[];
  swing_mix: (Rates & { swing_type: string | null })[];
  type_mix: (Rates & { bb_type: BallType })[];
  power_mix: Band[];
  angle_mix: Band[];
  grid: GridCell[];
  grid_meta: { angle_min: number; angle_max: number; angle_bins: number; power_bin: number; source: string | null };
  by_char: (Rates & { char: string })[];
  notes: LabNote[];
  /** These balls as the game recaps judge them; null without baselines. `landing`: any used the landing model. */
  luck: { balls: number; hits: number; xh: number; z: number | null; verdict: "lucky" | "unlucky" | null; landing: boolean } | null;
  spray: SprayPoint[];
  overall: Rates;
  /** The same, without bunts. */
  swung: Rates;
  /** Curve, charge and changeup. Contact rows only, so a strikeout usually isn't in it. */
  pitch_mix: PitchMix;
  /** Push or pull on balls that ended a plate appearance. */
  push_mix: (Rates & { push_pull: string; avg_landing_x: number | null })[];
  /** Where the bat was, and where the ball came down. `bat_x`/`bat_z` are null until parsed. */
  bat: BatPoint[];
}

export interface GridCell extends Rates {
  power: number;
  power_hi: number;
  angle_bin: number;
  angle_lo: number;
  angle_hi: number;
  /** Community hit rate for balls like these (contact type, power, launch angle). */
  xba: number | null;
  xslg: number | null;
  xba_n: number;
}

export interface RecordData {
  W: number;
  L: number;
  T: number;
  streak: string;
  run_diff: number;
  timeline: { game_id: number; date: string; opponent: string; stadium: string; result: Result; run_diff: number; wins: number; losses: number }[];
  by_stadium: Record<string, Partial<Record<"W" | "L" | "T", number>>>;
}

export interface Pool {
  key: string;
  label: string;
  games: number;
  tag_set: number | null;
  default: boolean;
  used_by: number[];
}

export interface Baselines {
  pool: { label: string; games: number; tag_set: number | null } | null;
  weights: Record<string, number | string> | null;
  pools: Pool[];
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function getJson<T>(path: string): Promise<T> {
  const res = await (import.meta.env.MODE === "pages" ? fetchDemo(path) : fetch(path));
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

interface ApiState<T> {
  path: string | null;
  data: T | null;
  error: ApiError | Error | null;
}

/** Fetch a path; refetch when it changes, and every `pollMs` if given.
 *  Data is tagged with the path it came from, so a new path never shows the old
 *  path's data (or error) while it loads. Polls keep the last good data on error. */
export function useApi<T>(path: string | null, pollMs?: number) {
  const [state, setState] = useState<ApiState<T>>({ path: null, data: null, error: null });

  useEffect(() => {
    if (!path) return;
    let alive = true;
    const load = () => {
      getJson<T>(path)
        .then((d) => alive && setState({ path, data: d, error: null }))
        .catch((e) => alive && setState((s) => ({ path, data: s.path === path ? s.data : null, error: e })));
    };
    load();
    const timer = pollMs && import.meta.env.MODE !== "pages" ? window.setInterval(load, pollMs) : undefined;
    return () => {
      alive = false;
      if (timer) window.clearInterval(timer);
    };
  }, [path, pollMs]);

  const current = path !== null && state.path === path;
  return { data: current ? state.data : null, error: current ? state.error : null, loading: !current };
}

export const WHOSE_LABEL: Record<Whose, string> = { mine: "Your team", opp: "Opponents", all: "Both" };

export function parseWhose(v: string | null | undefined, fallback: Whose = "mine"): Whose {
  return v === "mine" || v === "opp" || v === "all" ? v : fallback;
}

/** Normalize spray points from game detail (landing_x/z) and hitting (x/z). */
export function sprayXY(p: SprayPoint) {
  return {
    x: p.x ?? p.landing_x ?? null,
    z: p.z ?? p.landing_z ?? null,
    outcome: p.outcome ?? p.pa_outcome ?? "",
    char: p.char ?? p.batter_char ?? "",
    power: p.power ?? p.ball_power ?? null,
  };
}

/* ---------- stories, trophies, sessions ---------- */

export interface Feat {
  key: string;
  team: Side;
  char: string | null;
  detail: string | null;
  event_num: number | null;
  name: string;
  kind: AchievementKind;
}

export type AchievementKind = "batting" | "pitching" | "team" | "dubious";

export interface Star {
  char: string;
  team: Side;
  wpa: number;
  batting: number;
  pitching: number;
  baserunning: number;
  lines: string[];
}

export interface Ball {
  char: string;
  team: Side;
  outcome: string;
  distance: number | null;
  power: number | null;
  height: number | null;
  inning: number;
  half: 0 | 1;
  event_num: number;
}

export interface PlayRef {
  event_num: number; inning: number; half: 0 | 1; batter: string; pitcher: string; outcome: string; runs: number;
  phrase: string;
  /** For the batting team. */
  wpa: number;
}

export interface Surprise extends PlayRef {
  team: Side;
  kind: OddsKind;
  label: string;
  why: string;
  p: number;
  xba: number | null;
  stakes: number;
  score: number;
  /** Expected win probability added, batting team's view. */
  x_wpa: number | null;
  /** The other way it could have gone; wpa is the batting team's. */
  alt: (WhatIf & { wpa: number }) | null;
}

export interface LuckRow {
  balls: number;
  hits: number;
  /** Expected hits (summed xBA), on balls from trusted cells. */
  xh: number;
  diff: number;
  /** The spread chance alone gives the hit total. */
  sd: number;
  z: number | null;
  /** Set only two spreads or more from expected. */
  verdict: "lucky" | "unlucky" | null;
}

export interface Moment extends PlayRef {
  team: Side;
  kinds: (OddsKind | "swing" | "walk_off")[];
  wpa_home: number;
  title: string;
  label: string | null;
  p: number | null;
}

export interface GameStory {
  surprises: Surprise[];
  luck: { teams: Record<Side, LuckRow>; batters: (LuckRow & { char: string; team: Side })[] };
  moments: Moment[];
  headline: string;
  notes: string[];
  tags: { key: string; label: string }[];
  stars: Star[];
  excitement: Excitement;
  winner: Side | null;
  winner_low_wp: number | null;
  turning_point: PlayRef | null;
  lead_changes: number;
  ties: number;
  max_deficit: Record<Side, { runs: number; inning: number | null; half: number | null }>;
  max_lead: Record<Side, number>;
  longest_hit: Ball | null;
  hardest_hit: Ball | null;
  feats: Feat[];
}

/** A game as a record or feat refers to it. */
export interface GameRef {
  game_id: number;
  date: string | null;
  opponent: string | null;
  result: Result;
  score: string;
}

/** comeback: the winner's lowest win probability ("from 5%"); odds: a chance shown as "1 in 300". */
export type RecordFormat = "int" | "dec" | "pct" | "wpa" | "dist" | "comeback" | "odds";

export interface RecordMark extends GameRef {
  char: string | null;
  value: number;
  event_num: number | null;
  detail: string | null;
}

export interface RecordSet extends RecordMark {
  key: string;
  name: string;
  format: RecordFormat;
  prev: { value: number; char: string | null; game_id: number; date: string | null };
  standing: boolean;
  /** A record streak that kept going. */
  extends: boolean;
}

export interface Chase {
  key: "win_streak" | "hit_streak";
  char: string | null;
  current: number;
  record: number;
  /** The active streak is the record itself. */
  own: boolean;
}

export interface RecordBook {
  key: string;
  name: string;
  scope: "team" | "char" | "play" | "streak";
  format: RecordFormat;
  better: "high" | "low";
  holder: RecordMark | null;
  top: RecordMark[];
  history: (RecordMark & { prev: { value: number; char: string | null; game_id: number; date: string | null } | null })[];
  set_in_latest: boolean;
}

export interface FeatInstance extends GameRef {
  char: string | null;
  detail: string | null;
  event_num: number | null;
  first: boolean;
}

export interface Achievement {
  key: string;
  name: string;
  description: string;
  kind: AchievementKind;
  count: number;
  games: number;
  first: FeatInstance | null;
  last: FeatInstance | null;
  recent: FeatInstance[];
  new_in_latest: boolean;
  first_in_latest: boolean;
}

/** A character's hitting streaks. Streaks count games with an at-bat; a walks-only game doesn't count. */
export interface HitStreak {
  char: string;
  /** Games in a row with a hit, and in a row without one. */
  current: number;
  hitless: number;
  best: number;
  best_end: GameRef | null;
  /** Games played, games with an at-bat, games with a hit. */
  games: number;
  ab_games: number;
  hit_games: number;
  /** Per-game hit rate, pulled toward the team's. */
  rate: number | null;
  /** How likely the current streak is at that rate. Hot or Cold when it is unlikely enough (career.STREAK_ODDS). */
  hot_odds: number | null;
  cold_odds: number | null;
  hot: boolean;
  cold: boolean;
}

export interface Trophies {
  games: number;
  latest_game_id: number | null;
  records: RecordBook[];
  achievements: Achievement[];
  streaks: {
    result: {
      current: { result: Result; games: number; since: GameRef } | null;
      best_win: { games: number; start: GameRef; end: GameRef } | null;
      best_loss: { games: number; start: GameRef; end: GameRef } | null;
    };
    hitting: HitStreak[];
  };
  chases: Chase[];
}

export interface SessionPerformer {
  char: string; G: number; PA: number; AB: number; H: number; HR: number; RBI: number; K: number;
  outs: number; ER: number; pK: number; wpa: number;
}

export interface Session {
  night: string;
  label: string;
  W: number; L: number; T: number;
  runs_for: number;
  runs_against: number;
  games: (GameSummary & { headline: string; excitement: Excitement; feats: (FeatInstance & { key: string })[] })[];
  mvp: SessionPerformer | null;
  performers: SessionPerformer[];
  feats: (FeatInstance & { key: string })[];
  records: RecordSet[];
}

export interface GameContext {
  game_id: number;
  night: string;
  night_label: string;
  game_number: number;
  night_games: number;
  night_record: { W: number; L: number; T: number };
  career_game_number: number;
  career_games: number;
  excitement_rank: number;
  records: RecordSet[];
  feats: (FeatInstance & { key: string; name: string; kind: AchievementKind })[];
}

/** The night a game belongs to: local date with days starting at 6 AM (matches the server). */
export function nightOf(d: Date): string {
  const t = new Date(d.getTime() - 6 * 3600_000);
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
}


/** One pitch type's numbers for one pitcher (or every pitch, as `all`). */
export interface PitchStats {
  thrown: number;
  speed: number | null;
  swings: number;
  whiffs: number;
  swing_pct: number | null;
  whiff_pct: number | null;
  /** Plate appearances that ended on this pitch. */
  pa: number; ab: number; h: number; k: number; hr: number;
  k_pct: number | null;
  avg: number | null;
  /** Expected hits per at-bat: 0 for a strikeout, contact odds for a ball in play. */
  xba: number | null;
  xba_ab: number;
  outcomes: Record<"K" | "OUT" | "1B" | "2B" | "3B" | "HR", number>;
}

export interface ArsenalPitch extends PitchStats {
  pitch: string;
  usage: number;
}

export interface SeqDot {
  pitch: string;
  thrown: number;
  usage: number;
  xba: number | null;
  xba_ab: number;
  swings: number;
  whiffs: number;
  whiff_pct: number | null;
}

export interface SeqRow { label: string; key: string; n: number; dots: SeqDot[] }

export interface PitchingBreakdown {
  pitcher: string;
  pitches: number;
  batters: number;
  games: number;
  has_xba: boolean;
  arsenal: { read: string | null; types: ArsenalPitch[]; all: PitchStats; thin_thrown: number };
  sequencing: { read: string | null; overall_xba: number | null; groups: { title: string; rows: SeqRow[] }[]; solid_ab: number };
}

export interface PitcherOption { char: string; team: Side | null; whose: Whose | null; pitches: number }

export interface Pitching {
  game_id: number | null;
  side: Whose | null;
  label: string | null;
  pitchers: PitcherOption[];
  selected: { char: string; team: Side | null; whose: Whose | null } | null;
  breakdown: PitchingBreakdown | null;
}

/** One pitcher's (or a whole staff's) overall and advanced line: /api/pitching/stats. */
export interface PitcherStats {
  char: string;
  games: number;
  pitching: PitchingLine & { ERA_minus: number | null; FIP_minus: number | null; ERA_reg: number | null };
  /** The league in your games (both teams, by kind of opponent), for ERA- and FIP-. */
  lg: { ERA: number | null; wOBA: number | null };
  /** Batting against, from the plays. */
  against: { PA: number; AVG: number | null; OBP: number | null; SLG: number | null; OPS: number | null;
    BABIP: number | null; wOBA: number | null; HR: number; XBH: number };
  /** What batters did with the pitches (local games only). */
  pitches: { pitches: number; swing_pct: number | null; whiff_pct: number | null; zone_pct: number | null;
    chase_pct: number | null; star_pct: number | null; xBA: number | null; xba_ab: number };
  wpa: number;
}

export interface PitchingStats { side: Whose | null; label: string | null; team: PitcherStats; pitchers: PitcherStats[]; notes: LabNote[] }

/** A side's totals over every game: /api/team. */
export interface TeamStats {
  side: Whose | null;
  record: { G: number; W: number; L: number; T: number; RS: number; RA: number;
    RS_per_game: number | null; RA_per_game: number | null; innings: number };
  batting: BattingLine;
  regressed: CharSummary["regressed"];
  lg: CharSummary["lg"];
  park_factor: number;
  wpa: { batting: number; pitching: number; baserunning: number };
  /** The cards each stat page opens with (findings.py). */
  notes: { batting: LabNote[]; pitching: LabNote[]; fielding: LabNote[] };
  fielding_runs: number;
  /** Every fielder's tallies summed (queries.FIELD_TOTAL_KEYS). */
  fielding: { runs: number; range_runs: number; arm_runs: number; dp_runs: number; hits_saved: number; balls: number;
    errors: number; misplays: number; dps: number; dp_chances: number; kills: number; arm_chances: number };
  results: TeamResults;
  pitching: PitchingStats;
}

export interface WLT { G: number; W: number; L: number; T: number }

/** How a side's games went (queries._team_results). */
export interface TeamResults {
  splits: (WLT & { key: string; label: string })[];
  shutouts: { for: number; against: number };
  pythag: { pct: number | null; W: number | null; exp: number };
  blowout_margin: number;
  /** Runs per half-inning batted; innings past a game's length fold into "Extras". */
  by_inning: { inning: string; halves: number; RS: number; RA: number; RS_per: number | null; RA_per: number | null }[];
}
