import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { GameDetail, Moment, Play, Side, SprayPoint } from "../api";
import { KIND_LABEL, TIER_LABEL, feet, halfInning, oneIn, pct, signed } from "../format";
import { pitchLabel, sentence } from "./PlayByPlay";
import { BASE_DIST, FieldBackground, VIEW, toY } from "./SprayChart";
import { KindShape, ballVerdict, oddsNote } from "./Surprise";

// Home, 1B, 2B, 3B, home again, in metres (x right, z toward center field).
const S = BASE_DIST * Math.SQRT1_2;
const BASES: [number, number][] = [[0, 0], [S, S], [0, 2 * S], [-S, S], [0, 0]];
const MOUND: [number, number] = [0, S * 0.95];
const STEP_MS = 2600;
const HOLD_MS = 650;
const SPEEDS = [1, 2, 4];
const STICKER: Record<string, string> = { lucky: "Lucky!", robbed: "Robbed!", long_shot: "Long shot!", fooled: "Fooled!" };
const NO_MOMENTS: Moment[] = []; // one array for every render, so memos keyed on it hold

const FLASH: Record<string, string> = {
  HR: "HOME RUN!", "3B": "TRIPLE!", "2B": "DOUBLE", "1B": "SINGLE", BB: "WALK", HBP: "HIT BY PITCH",
  K: "STRIKEOUT", OUT: "OUT", SF: "SAC FLY", SH: "SAC BUNT", ROE: "ERROR", FC: "FIELDER'S CHOICE",
};
const BATTER_TO: Partial<Record<string, number>> = { "1B": 1, "2B": 2, "3B": 3, HR: 4, BB: 1, HBP: 1, ROE: 1, FC: 1 };

type Dest = number | "out";
interface Runner { char: string; from: number; to: Dest; batter: boolean }

/** Who runs where on a play: runners on base before it, plus the batter. */
function runnersOf(p: Play): Runner[] {
  const afterPos = new Map<string, number>();
  if (p.after.outs < 3) {
    for (const [b, c] of Object.entries(p.after.runners)) if (c) afterPos.set(c, Number(b[0]));
  }
  const moves = new Map(p.moves.map((m) => [m.char, m.to]));
  let runs = p.runs - (p.outcome === "HR" ? 1 : 0);
  const batterTo: Dest = afterPos.get(p.batter) ?? BATTER_TO[p.outcome] ?? "out";
  // Outs the play made that no one is charged with yet; a runner Rio left without a
  // result (as on a walk-off) only takes one of these, otherwise he stays put.
  let outs = Math.min(3, p.after.outs) - p.before.outs - (batterTo === "out" ? 1 : 0)
    - p.moves.filter((m) => m.to === "out").length;
  const out: Runner[] = [];
  const before = Object.entries(p.before.runners)
    .filter((e): e is [string, string] => Boolean(e[1]))
    .map(([b, c]) => ({ base: Number(b[0]), char: c }))
    .sort((a, b) => b.base - a.base); // lead runner first: he's the one who scores
  for (const { base, char } of before) {
    let to: Dest;
    const m = moves.get(char);
    if (afterPos.has(char)) to = afterPos.get(char)!;
    else if (m === "home") to = 4;
    else if (m === "out") to = "out";
    else if (typeof m === "number") to = m;
    else if (runs > 0) to = 4;
    else if (outs > 0) { to = "out"; outs -= 1; }
    else to = base;
    if (to === 4) runs -= 1;
    out.push({ char, from: base, to, batter: false });
  }
  out.push({ char: p.batter, from: 0, to: batterTo, batter: true });
  return out;
}

/** A point `t` of the way along the base path from base a to base b. */
function along(a: number, b: number, t: number): [number, number] {
  const n = b - a;
  if (n <= 0) return BASES[a];
  const pos = Math.min(1, Math.max(0, t)) * n;
  const i = Math.min(Math.floor(pos), n - 1);
  const f = pos - i;
  const [x1, z1] = BASES[a + i];
  const [x2, z2] = BASES[a + i + 1];
  return [x1 + (x2 - x1) * f, z1 + (z2 - z1) * f];
}

const ease = (t: number) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2);
const clamp01 = (t: number) => Math.min(1, Math.max(0, t));
const phase = (t: number, a: number, b: number) => clamp01((t - a) / (b - a));

function teamColor(mySide: Side | null, team: Side) {
  if (mySide == null) return team === "home" ? "var(--you)" : "var(--opp)";
  return team === mySide ? "var(--you)" : "var(--opp)";
}

function RunnerMark({ r, t, color, hasBall }: { r: Runner; t: number; color: string; hasBall: boolean }) {
  const start = hasBall ? 0.32 : 0.22;
  const u = ease(phase(t, start, 0.92));
  let pos: [number, number];
  let opacity = 1;
  let x = false;
  if (r.to === "out") {
    // Strikeouts stay at the plate; everyone else is cut down on the way.
    pos = r.batter && !hasBall ? BASES[0] : along(r.from, r.from + 1, u * 0.55);
    x = t > 0.7;
    opacity = 1 - phase(t, 0.84, 1);
  } else {
    pos = along(r.from, r.to, u);
    if (r.to === 4) opacity = 1 - phase(t, 0.86, 1);
  }
  const [px, pz] = r.batter && t < start ? [2.6, -0.4] : pos;
  const y = toY(pz);
  if (opacity <= 0.01) return null;
  return (
    <g opacity={opacity} className="rp-runner">
      <circle cx={px} cy={y} r={2.1} fill={color} stroke="var(--panel)" strokeWidth={0.7} />
      {x && <path d={`M ${px - 2} ${y - 2} l 4 4 m 0 -4 l -4 4`} stroke="var(--loss)" strokeWidth={0.9} />}
      {!(r.to === 4 && u > 0.97) && <text x={px} y={y - 3.2} textAnchor="middle" className="rp-label">{r.char}</text>}
    </g>
  );
}

function Ball({ c, t }: { c: SprayPoint; t: number }) {
  const lx = c.landing_x ?? c.x;
  const lz = c.landing_z ?? c.z;
  if (lx == null || lz == null) return null;
  const u = phase(t, 0.2, 0.62);
  if (u <= 0) return null;
  const H = c.max_height ?? 8;
  const gx = lx * u;
  const gz = lz * u;
  const h = 4 * H * u * (1 - u);
  const y = toY(gz);
  const lift = h * 0.55; // a three-quarter view: height reads as screen-up
  // Trail from home to here.
  const steps = 14;
  const trail = Array.from({ length: steps + 1 }, (_, i) => {
    const v = (u * i) / steps;
    const hh = 4 * H * v * (1 - v) * 0.55;
    return `${(lx * v).toFixed(2)},${(toY(lz * v) - hh).toFixed(2)}`;
  }).join(" ");
  return (
    <g className="rp-ball">
      <polyline points={trail} fill="none" stroke="var(--ink)" strokeOpacity={0.35} strokeWidth={0.6} strokeDasharray="1.4 1" />
      <ellipse cx={gx} cy={y} rx={1.4} ry={0.7} fill="var(--ink)" opacity={0.25} />
      <circle cx={gx} cy={y - lift} r={1.1 + h * 0.025} fill="var(--chalk)" stroke="var(--ink)" strokeWidth={0.45} />
      {u >= 1 && <circle cx={lx} cy={toY(lz)} r={3} fill="none" stroke="var(--ink)" strokeOpacity={0.5} strokeWidth={0.5} />}
    </g>
  );
}

/** Where the moments sit along the scrubber; click one to jump there. */
function MomentTicks({ moments, index, count, current, onJump }: {
  moments: Moment[];
  index: Map<number, number>;
  count: number;
  current: number;
  onJump: (k: number) => void;
}) {
  return (
    <div className="rp-ticks" aria-label="Key moments">
      {moments.map((m) => {
        const k = index.get(m.event_num);
        if (k == null) return null;
        const kind = m.kinds.find((x) => x !== "swing" && x !== "walk_off") ?? null;
        const frac = count > 1 ? k / (count - 1) : 0;
        return (
          <button key={m.event_num} type="button" className={`rp-tick${k === current ? " on" : ""}`}
                  style={{ left: `calc(${frac} * (100% - 16px) + 8px)` }}
                  title={`${halfInning(m.inning, m.half)} ${m.title}`} aria-label={`${halfInning(m.inning, m.half)} ${m.title}`}
                  onClick={() => onJump(k)}>
            <svg width="12" height="12" viewBox="-6 -6 12 12" aria-hidden="true">
              {kind ? <KindShape kind={kind} r={4.4} stroke="var(--panel)" strokeWidth={1.2} />
                : <rect x={-1.6} y={-5} width={3.2} height={10} rx={1.6} fill={m.kinds.includes("walk_off") ? "var(--gold-deep)" : "var(--ink-2)"} />}
            </svg>
          </button>
        );
      })}
    </div>
  );
}

/** Watch the game back: each plate appearance animated on the field, with the score,
 *  count and win probability alongside. The highlights reel plays only the key moments. */
export function GameReplay({ detail, selectedEvent, watch, reel, onShowEvent }: {
  detail: GameDetail;
  selectedEvent?: number | null;
  /** A request to animate one play; `n` changes on every request. */
  watch?: { ev: number; n: number } | null;
  /** A request to play the highlights reel; `n` changes on every request. */
  reel?: { n: number } | null;
  /** The plate appearance on screen, including ones the scrubber moved to. */
  onShowEvent?: (eventNum: number) => void;
}) {
  const panel = useRef<HTMLElement>(null);
  const plays = detail.plays;
  const clipId = useId();
  const [pos, setPos] = useState({ i: 0, t: 1 });
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const reduced = useMemo(() => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches, []);
  const posRef = useRef(pos);
  posRef.current = pos;
  const playingRef = useRef(playing);
  playingRef.current = playing;
  const { i, t } = pos;

  const contacts = useMemo(() => new Map(detail.contacts.map((c) => [c.event_num, c])), [detail.contacts]);
  const moments = detail.story.moments ?? NO_MOMENTS;
  const playIndex = useMemo(() => new Map(plays.map((p, k) => [p.event_num, k])), [plays]);
  // The highlights reel: play indices to visit, and which one is showing.
  const reelPlays = useMemo(() => moments.map((m) => playIndex.get(m.event_num)).filter((k): k is number => k != null),
    [moments, playIndex]);
  const [reelAt, setReelAt] = useState<number | null>(null);
  const reelRef = useRef<number | null>(reelAt);
  reelRef.current = reelAt;

  const go = useCallback((k: number, animate = true) => {
    setPos({ i: Math.max(0, Math.min(plays.length - 1, k)), t: animate && !reduced ? 0 : 1 });
  }, [plays.length, reduced]);

  // Keep in step with a play selected elsewhere on the page, without animating.
  useEffect(() => {
    if (selectedEvent == null) return;
    const k = plays.findIndex((p) => p.event_num === selectedEvent);
    if (k >= 0) {
      go(k, false);
      setPlaying(false);
      setReelAt(null);
    }
  }, [selectedEvent, plays, go]);

  useEffect(() => {
    const ev = plays[i]?.event_num;
    if (ev != null) onShowEvent?.(ev);
  }, [i, plays, onShowEvent]);

  const startReel = useCallback(() => {
    if (!reelPlays.length) return;
    setReelAt(0);
    go(reelPlays[0]);
    setPlaying(true);
  }, [reelPlays, go]);
  const stopReel = () => setReelAt(null);

  useEffect(() => {
    if (!reel) return;
    startReel();
    panel.current?.scrollIntoView({ block: "start", behavior: "smooth" });
    panel.current?.focus({ preventScroll: true });
  }, [reel]);

  useEffect(() => {
    if (!watch) return;
    const k = plays.findIndex((p) => p.event_num === watch.ev);
    if (k < 0) return;
    go(k);
    setPlaying(false);
    setReelAt(null);
    panel.current?.scrollIntoView({ block: "start", behavior: "smooth" });
    panel.current?.focus({ preventScroll: true });
  }, [watch, plays, go]);

  // Runs while autoplaying, or while a single stepped play is still animating.
  const animating = playing || t < 1;
  useEffect(() => {
    if (!animating) return;
    let raf = 0;
    let last = performance.now();
    let hold = 0;
    const tick = (now: number) => {
      const dt = (now - last) * speed;
      last = now;
      let { i: k, t: u } = posRef.current;
      if (u < 1) {
        u = reduced ? 1 : Math.min(1, u + dt / STEP_MS);
      } else if (!playingRef.current) {
        return;
      } else {
        hold += dt;
        const r = reelRef.current;
        // The reel lingers on each moment so the sticker and swing can land.
        if (hold >= (reduced ? 1800 : r != null ? HOLD_MS * 2.4 : HOLD_MS)) {
          hold = 0;
          if (r != null) {
            if (r + 1 >= reelPlays.length) {
              setPlaying(false);
              setReelAt(null);
              return;
            }
            setReelAt(r + 1);
            k = reelPlays[r + 1];
          } else if (k + 1 >= plays.length) {
            setPlaying(false);
            return;
          } else {
            k += 1;
          }
          u = 0;
        }
      }
      if (k !== posRef.current.i || u !== posRef.current.t) setPos({ i: k, t: u });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [animating, speed, plays.length, reduced, reelPlays]);

  const onKey = (e: React.KeyboardEvent) => {
    if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
    // Space on a focused button presses that button.
    if (e.key === " " && !(e.target instanceof HTMLButtonElement)) { e.preventDefault(); setPlaying((v) => !v); }
    else if (e.key === "ArrowRight") { e.preventDefault(); stopReel(); go(i + 1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); stopReel(); go(i - 1); }
  };

  if (!plays.length) return null;
  const p = plays[i];
  const mySide = detail.game.my_side;
  const color = teamColor(mySide, p.batting_team);
  const runners = runnersOf(p);
  const c = contacts.get(p.event_num);
  const hasBall = Boolean(c && (c.landing_x ?? c.x) != null && p.outcome !== "K" && p.outcome !== "BB" && p.outcome !== "HBP");
  const done = t >= 0.86;
  const state = done ? p.after : p.before;
  const [away, home] = state.score;
  const wpOf = (hw: number) => (mySide === "away" ? 1 - hw : hw);
  const wpBefore = wpOf(p.before.home_wp);
  const wpNow = wpOf(state.home_wp);
  const swing = mySide ? p.wpa_mine ?? 0 : p.wpa_home;
  const pitchesShown = Math.max(1, Math.ceil(phase(t, 0, 0.22) * p.pitch_seq.length));
  // Outs read as how they happened: FLYOUT, GROUNDOUT, DOUBLE PLAY.
  const flash = t > 0.55 ? (p.outcome === "OUT" && p.how?.label ? p.how.label.toUpperCase() : FLASH[p.outcome] ?? p.outcome) : null;
  const fielding: Side = p.batting_team === "away" ? "home" : "away";
  const wpLabel = mySide ? "Your win probability" : `${detail.linescore.home.player} win probability`;
  const width = VIEW.maxX - VIEW.minX;
  const odds = p.odds;
  const landed = t > 0.62;
  const showOdds = hasBall && odds?.xba != null;
  const sticker = odds?.kind && t > 0.6 ? odds.kind : null;
  const moment = moments.find((m) => m.event_num === p.event_num);

  return (
    <section ref={panel} className="panel replay" aria-label="Game replay" tabIndex={-1} onKeyDown={onKey}>
      <div className="panel-head">
        <h2>Replay</h2>
        <span className="note">space to play · ← → to step · ★ for the highlights</span>
      </div>
      <div className="replay-grid">
        <div className="replay-field">
          {reelAt != null && (
            <div className="rp-reel-chip" aria-live="polite">
              <span className="live-dot" aria-hidden="true" />Highlights {reelAt + 1}/{reelPlays.length}
              {moment && <span className="rp-reel-title">{moment.title}</span>}
            </div>
          )}
          {sticker && odds && (
            <div key={`${i}-sticker`} className={`rp-sticker rp-sticker-${sticker}`} aria-hidden="true">
              <svg width="18" height="18" viewBox="-9 -9 18 18"><KindShape kind={sticker} r={6.5} fill="currentColor" /></svg>
              <span>{STICKER[sticker]}<small>{oneIn(odds.p)}</small></span>
            </div>
          )}
          <svg viewBox={`${VIEW.minX} 0 ${width} ${VIEW.maxZ + 4}`} role="img"
               aria-label={`${p.half === 0 ? "Top" : "Bottom"} ${p.inning}: ${sentence(p)}`}>
            <FieldBackground clipId={clipId} fence={detail.fence} />
            <g className="rp-pitcher">
              <circle cx={MOUND[0]} cy={toY(MOUND[1])} r={1.9} fill={teamColor(mySide, fielding)} stroke="var(--panel)" strokeWidth={0.6} />
              <text x={MOUND[0]} y={toY(MOUND[1]) + 4.6} textAnchor="middle" className="rp-label muted-label">{p.pitcher}</text>
            </g>
            {hasBall && c && <Ball c={c} t={t} />}
            {runners.map((r) => <RunnerMark key={r.char} r={r} t={t} color={color} hasBall={hasBall} />)}
            {flash && (
              <text key={`${i}-flash`} x={0} y={toY(64)} textAnchor="middle" className={`rp-flash${p.runs ? " scoring" : ""}`}>
                {flash}{p.runs ? ` +${p.runs}` : ""}
              </text>
            )}
          </svg>
        </div>
        <div className="replay-side">
          <div className="rp-board">
            <div className="rp-inning">{p.half === 0 ? "▲" : "▼"}{p.inning}<span className="rp-outs" aria-label={`${state.outs} outs`}>
              {[0, 1, 2].map((k) => <i key={k} className={k < Math.min(3, state.outs) ? "on" : ""} />)}
            </span></div>
            {(["away", "home"] as Side[]).map((s) => (
              <div key={s} className={`rp-team${p.batting_team === s ? " batting" : ""}`}>
                <span className="team-dot" style={{ background: teamColor(mySide, s) }} />
                <span className="rp-team-name">{detail.linescore[s].player}{mySide === s ? " (you)" : ""}</span>
                <span className={`rp-score${done && p.runs && p.batting_team === s ? " bump" : ""}`}>{s === "away" ? away : home}</span>
              </div>
            ))}
          </div>
          <div className="rp-matchup"><strong>{p.batter}</strong> <span className="muted">vs {p.pitcher}</span></div>
          <div className="pbp-pitches rp-pitches" aria-label="Pitch sequence">
            {p.pitch_seq.slice(0, pitchesShown).map((pt, k) => {
              // The last pitch's result waits for the play, so the chips don't give it away.
              const hidden = k === p.pitch_seq.length - 1 && t <= 0.55;
              return (
                <span key={k} className={`pitch${pt.result === "Pickoff" ? " pickoff" : ""}`}>
                  <span className="count">{pt.balls}-{pt.strikes}</span>{" "}
                  {hidden ? "…" : pt.result === "Pickoff" ? "Pickoff throw" : pitchLabel(p, k)}
                </span>
              );
            })}
          </div>
          <p className="rp-text">{t > 0.55 ? sentence(p) : " "}</p>
          {p.contact && t > 0.55 && (
            <p className="small muted rp-contact">
              {[p.contact.contact_type && `${p.contact.contact_type}`, p.contact.swing_type && p.contact.swing_type !== "None" && `${p.contact.swing_type} swing`,
                p.contact.ball_power != null && `power ${Math.round(p.contact.ball_power)}`,
                p.contact.distance != null && feet(p.contact.distance)].filter(Boolean).join(" · ")}
            </p>
          )}
          {showOdds && t > 0.18 && (
            <div className={`rp-odds${landed ? " landed" : ""}${odds!.kind ? ` rp-odds-${odds!.kind}` : ""}`}>
              <div className="rp-odds-label small">
                <span>Hit chance</span>
                <strong>{pct(odds!.xba! * Math.min(1, phase(t, 0.18, 0.5)))}</strong>
              </div>
              <div className="rp-odds-track"><i style={{ width: `${odds!.xba! * 100 * Math.min(1, phase(t, 0.18, 0.5))}%` }} /></div>
              <div className="small rp-odds-verdict">
                {landed ? ballVerdict(p) : <span className="muted">in play…</span>}
                {landed && odds!.kind && <strong> · {KIND_LABEL[odds!.kind]}: {oddsNote(p)}</strong>}
                {landed && !odds!.kind && odds!.tier && odds!.tier !== "expected" && (
                  <span className="muted"> · {TIER_LABEL[odds!.tier]}: {oddsNote(p)}</span>
                )}
              </div>
            </div>
          )}
          <div className="rp-wp">
            <div className="rp-wp-label small"><span>{wpLabel}</span><span><strong>{pct(wpNow)}</strong>
              {done && Math.abs(swing) >= 0.005 && <span className={swing >= 0 ? "delta-up" : "delta-down"}> {signed(Math.round(swing * 100))}%</span>}</span></div>
            <div className="rp-wp-track">
              <i className="rp-wp-before" style={{ width: `${wpBefore * 100}%` }} />
              <i className="rp-wp-now" style={{ width: `${wpNow * 100}%` }} />
              <span className="rp-wp-mid" />
            </div>
          </div>
        </div>
      </div>
      <div className="replay-controls">
        <button type="button" className="rp-btn" onClick={() => { stopReel(); go(0, false); setPlaying(false); }} aria-label="Back to the first play">⏮</button>
        <button type="button" className="rp-btn" onClick={() => { stopReel(); go(i - 1); }} aria-label="Previous play">◀</button>
        <button type="button" className="rp-btn rp-play" onClick={() => {
          if (!playing && reelAt == null && i === plays.length - 1 && t >= 1) go(0);
          setPlaying((v) => !v);
        }} aria-label={playing ? "Pause" : "Play"}>{playing ? "❚❚" : "▶"}</button>
        <button type="button" className="rp-btn" onClick={() => { stopReel(); go(i + 1); }} aria-label="Next play">▶▶</button>
        <div className="rp-scrub">
          <MomentTicks moments={moments} index={playIndex} count={plays.length} current={i}
                       onJump={(k) => { stopReel(); setPlaying(false); go(k); }} />
          <input type="range" min={0} max={plays.length - 1} value={i} aria-label="Plate appearance"
                 onChange={(e) => { stopReel(); go(Number(e.target.value), false); setPlaying(false); }} />
        </div>
        <span className="small muted rp-pos">{i + 1}/{plays.length}</span>
        {reelPlays.length > 0 && (
          <button type="button" className={`rp-reel-btn${reelAt != null ? " on" : ""}`} aria-pressed={reelAt != null}
                  onClick={() => (reelAt != null ? (stopReel(), setPlaying(false)) : startReel())}>
            {reelAt != null ? "Stop highlights" : `★ Highlights (${reelPlays.length})`}
          </button>
        )}
        <div className="seg" role="group" aria-label="Speed">
          {SPEEDS.map((s) => <button key={s} type="button" aria-pressed={speed === s} onClick={() => setSpeed(s)}>{s}×</button>)}
        </div>
      </div>
    </section>
  );
}
