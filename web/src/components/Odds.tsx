import { useEffect, useMemo, useState } from "react";
import { useWidth } from "../hooks";
import { Link } from "react-router-dom";
import type { GameDetail, LuckRow, OddsKind, OddsTier, Play, PlayOdds, Side } from "../api";
import { KIND_LABEL, OUTCOME_LABEL, TIER_LABEL, halfInning, oneIn, pct, signed } from "../format";
import { sentence } from "./PlayByPlay";
import { KIND_ORDER, KindShape, OddsTag, ballVerdict } from "./Surprise";

const Y_TICKS = [1, 2, 4, 10, 25, 50, 100, 250];
/** odds.py's tiers as bands of "1 in n": the shaded ones are unlikely and longer. */
const BANDS: { from: number; to: number; tier: OddsTier }[] = [
  { from: 1, to: 2, tier: "expected" }, { from: 2, to: 4, tier: "toss_up" },
  { from: 4, to: 10, tier: "unlikely" }, { from: 10, to: Infinity, tier: "long_odds" },
];

/** "Robbed", "Toss-up", "Thin data": the word for a play's odds. */
function oddsWord(o: PlayOdds): string | null {
  if (o.kind) return KIND_LABEL[o.kind];
  if (o.tier) return TIER_LABEL[o.tier];
  return o.xba != null && !o.trusted ? "Thin data" : null;
}

function teamColor(mySide: Side | null, team: Side) {
  if (mySide == null) return team === "home" ? "var(--you)" : "var(--opp)";
  return team === mySide ? "var(--you)" : "var(--opp)";
}

/** Win probability for the viewer: theirs when they played, the home team's otherwise. */
function forViewer(detail: GameDetail, homeWp: number) {
  return detail.game.my_side === "away" ? 1 - homeWp : homeWp;
}

function swingOf(detail: GameDetail, p: Play) {
  return detail.game.my_side ? p.wpa_mine ?? 0 : p.wpa_home;
}

function title(p: Play) {
  const o = p.odds;
  if (o?.kind === "robbed") return `${p.batter} robbed`;
  if (o?.kind === "long_shot") return `${p.batter}'s long-shot homer`;
  if (o?.kind === "fooled") return `${p.pitcher} fools ${p.batter}`;
  if (o?.kind === "lucky" && o.label) return `${p.batter}'s ${o.label.toLowerCase()}`;
  return `${p.batter}: ${(p.how?.label ?? OUTCOME_LABEL[p.outcome] ?? p.outcome).toLowerCase()}`;
}

interface Dot { p: Play; x: number; n: number; kind: OddsKind | null }

/** Every ball in play (and every called-out surprise) by how unlikely it was and how far
 *  it moved the game. Up is long odds, right is good for you. */
function LuckScatter({ detail, dots, activeEvent, onPick }: {
  detail: GameDetail;
  dots: Dot[];
  activeEvent: number | null;
  onPick: (ev: number) => void;
}) {
  const [wrap, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const narrow = width < 480;
  const H = narrow ? 260 : 300;
  const M = { l: narrow ? 50 : 60, r: 18, t: 26, b: 36 };
  const w = Math.max(0, width - M.l - M.r);
  const h = H - M.t - M.b;
  const maxSwing = Math.max(0.15, ...dots.map((d) => Math.abs(d.x)));
  const m = Math.ceil(maxSwing / 0.1) * 0.1;
  const maxN = Math.max(10, ...dots.map((d) => d.n));
  const yMax = Y_TICKS.find((t) => t >= maxN) ?? Y_TICKS[Y_TICKS.length - 1];
  const sx = (v: number) => M.l + ((v + m) / (2 * m)) * w;
  const sy = (n: number) => M.t + (1 - Math.log(Math.min(n, yMax)) / Math.log(yMax)) * h;
  const yTicks = Y_TICKS.filter((t) => t <= yMax && (!narrow || t !== 2));
  const xTicks = [-m, -m / 2, 0, m / 2, m];
  // Name the longest shots, each on whichever side of its mark is clear of the others.
  const labels = new Map<number, "start" | "end">();
  const boxes: { x0: number; x1: number; y: number }[] = [];
  for (const d of dots.filter((d) => d.kind).sort((a, b) => b.n - a.n).slice(0, narrow ? 3 : 5)) {
    const cx = sx(d.x), cy = sy(d.n), len = d.p.batter.length * 7 + 4;
    const sides = (cx > M.l + w - len - 14 ? ["end", "start"] : ["start", "end"]) as ("start" | "end")[];
    const side = sides.find((sd) => {
      const x0 = sd === "start" ? cx + 10 : cx - 10 - len, x1 = x0 + len;
      return x0 >= 0 && !boxes.some((b) => Math.abs(b.y - cy) < 14 && x0 < b.x1 && x1 > b.x0)
        && !dots.some((o) => o !== d && o.kind && Math.abs(sy(o.n) - cy) < 8 && sx(o.x) > x0 - 4 && sx(o.x) < x1 + 4);
    });
    if (!side) continue;
    const x0 = side === "start" ? cx + 10 : cx - 10 - len;
    boxes.push({ x0, x1: x0 + len, y: cy });
    labels.set(d.p.event_num, side);
  }
  // Name each tier's band at its right edge, or its left when marks are in the way; a
  // band too thin for its name, or crowded at both ends, goes unnamed.
  const bands = BANDS.map((b) => {
    const top = sy(b.to), bottom = sy(b.from), y = (top + bottom) / 2;
    const len = TIER_LABEL[b.tier].length * 7.5 + 4;
    const clear = (x0: number) => !dots.some((d) => Math.abs(sy(d.n) - y) < 11 && sx(d.x) > x0 - 9 && sx(d.x) < x0 + len + 9)
      && !boxes.some((bx) => Math.abs(bx.y - y) < 13 && x0 < bx.x1 && x0 + len > bx.x0);
    const x0 = bottom - top < 13 ? null : [M.l + w - 6 - len, M.l + 6].find(clear) ?? null;
    return { ...b, top, bottom, y, x0 };
  });
  const mine = detail.game.my_side;
  const forWho = mine ? "you" : detail.linescore.home.player;
  const hot = dots.find((d) => d.p.event_num === (hover ?? -1));
  // Draw the quiet dots first so the surprises sit on top.
  const ordered = [...dots].sort((a, b) => Number(Boolean(a.kind)) - Number(Boolean(b.kind)) || a.n - b.n);

  return (
    <div className="luck-scatter" ref={wrap}>
      {width > 0 && (
        <svg width={width} height={H} role="img"
             aria-label={`${dots.length} plays by how unlikely they were and how much they swung win probability`}>
          {bands.map((b) => (
            <g key={b.tier}>
              {(b.tier === "unlikely" || b.tier === "long_odds") && b.bottom > b.top && (
                <rect x={M.l} y={b.top} width={w} height={b.bottom - b.top} className={`ls-band ls-band-${b.tier}`} />
              )}
              {b.x0 != null && <text x={b.x0} y={b.y} dy="0.32em" className="ls-band-label">{TIER_LABEL[b.tier]}</text>}
            </g>
          ))}
          {yTicks.map((t) => (
            <g key={t}>
              <line x1={M.l} x2={M.l + w} y1={sy(t)} y2={sy(t)} className="ls-grid" />
              <text x={M.l - 8} y={sy(t)} dy="0.32em" textAnchor="end" className="ls-tick">{t === 1 ? "sure thing" : `1 in ${t}`}</text>
            </g>
          ))}
          {xTicks.map((v) => (
            <text key={v} x={sx(v)} y={M.t + h + 16} textAnchor="middle" className="ls-tick">
              {v === 0 ? "0" : `${signed(Math.round(v * 100))}%`}
            </text>
          ))}
          <line x1={sx(0)} x2={sx(0)} y1={M.t} y2={M.t + h} className="ls-zero" />
          <text x={M.l + w / 2} y={H - 4} textAnchor="middle" className="ls-axis">win probability swing for {forWho}</text>
          <text x={M.l + 4} y={M.t - 10} className="ls-quad">← went against {forWho}</text>
          <text x={M.l + w - 4} y={M.t - 10} textAnchor="end" className="ls-quad">broke {mine ? "your" : `${forWho}'s`} way →</text>
          {ordered.map((d) => {
            const cx = sx(d.x), cy = sy(d.n);
            const active = d.p.event_num === activeEvent;
            const label = `${halfInning(d.p.inning, d.p.half)} ${title(d.p)}, ${oneIn(d.p.odds!.p)}, ${signed(Math.round(d.x * 100))}%`;
            return (
              <g key={d.p.event_num}
                 className={`ls-dot${d.kind ? " called" : ""}${active ? " active" : ""}`}
                 onPointerEnter={() => setHover(d.p.event_num)}
                 onPointerLeave={() => setHover(null)}
                 onClick={() => onPick(d.p.event_num)}
                 tabIndex={d.kind ? 0 : -1}
                 role={d.kind ? "button" : undefined}
                 aria-label={d.kind ? label : undefined}
                 onFocus={() => setHover(d.p.event_num)}
                 onBlur={() => setHover(null)}
                 onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(d.p.event_num); } }}>
                <circle cx={cx} cy={cy} r={12} fill="transparent" />
                {active && <circle cx={cx} cy={cy} r={11} className="ls-ring" />}
                <KindShape kind={d.kind} x={cx} y={cy} r={d.kind ? 6.5 : 5} stroke={d.kind ? "var(--panel)" : undefined}
                           strokeWidth={d.kind ? 2 : 0} />
                {labels.has(d.p.event_num) && (
                  <text x={cx + (labels.get(d.p.event_num) === "end" ? -10 : 10)} y={cy} dy="0.32em"
                        textAnchor={labels.get(d.p.event_num)} className="ls-label">{d.p.batter}</text>
                )}
              </g>
            );
          })}
        </svg>
      )}
      {hot && (
        <div className="chart-tip ls-tip" style={{
          left: Math.min(Math.max(sx(hot.x), 90), width - 90), top: sy(hot.n),
          transform: `translate(-50%, ${sy(hot.n) < 110 ? "18px" : "calc(-100% - 14px)"})`,
        }}>
          <div className="tip-value">{oneIn(hot.p.odds!.p)}
            <span className={hot.x >= 0 ? "delta-up" : "delta-down"}> {signed(Math.round(hot.x * 100))}%</span></div>
          <div className="tip-title">{halfInning(hot.p.inning, hot.p.half)} {title(hot.p)}</div>
          <div className="small muted">
            {oddsWord(hot.p.odds!) && <strong>{oddsWord(hot.p.odds!)}: </strong>}{hot.p.odds!.why ?? sentence(hot.p)}
          </div>
        </div>
      )}
      <div className="legend" aria-label="Legend">
        {KIND_ORDER.filter((k) => dots.some((d) => d.kind === k)).map((k) => (
          <span key={k}>
            <svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><KindShape kind={k} r={5} /></svg>
            {KIND_LABEL[k]}
          </span>
        ))}
        <span>
          <svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><KindShape kind={null} r={6} /></svg>
          Not called out
        </span>
      </div>
    </div>
  );
}

/** One play up close: its odds, its hit chance, and the way it could have gone. */
function Spotlight({ detail, p, onWatch }: { detail: GameDetail; p: Play; onWatch?: (ev: number) => void }) {
  const o = p.odds!;
  const heading = title(p);
  const [whatIf, setWhatIf] = useState(false);
  useEffect(() => setWhatIf(false), [p.event_num]);
  const swing = swingOf(detail, p);
  const expected = o.x_wpa_home == null ? null : (detail.game.my_side === "away" ? -o.x_wpa_home : o.x_wpa_home);
  const hit = ["1B", "2B", "3B", "HR"].includes(p.outcome);
  const who = detail.game.my_side ? "Your" : `${detail.linescore.home.player}'s`;
  const now = forViewer(detail, p.after.home_wp);
  const alt = o.alt ? forViewer(detail, o.alt.home_wp) : null;
  const ask = o.alt?.outcome === "OUT"
    ? (p.how?.type === "ground ball" ? "What if they'd fielded it?" : "What if it was caught?")
    : `What if it fell in for ${o.alt?.outcome === "1B" ? "a single" : o.alt?.outcome === "2B" ? "a double" : o.alt?.outcome === "3B" ? "a triple" : "a homer"}?`;
  return (
    <div className={`spotlight${o.kind ? ` spot-${o.kind}` : ""}`} aria-live="polite">
      <div className="spot-top">
        <OddsTag odds={o} size="lg" />
        <span className="small muted">{halfInning(p.inning, p.half)} · vs {p.pitcher}</span>
      </div>
      <div className="spot-odds">{oneIn(o.p)}</div>
      <div className="spot-title">
        <span className="team-dot" style={{ background: teamColor(detail.game.my_side, p.batting_team) }} aria-hidden="true" />
        {heading.startsWith(p.batter)
          ? <><Link to={`/characters/${encodeURIComponent(p.batter)}`}>{p.batter}</Link>{heading.slice(p.batter.length)}</>
          : heading}
      </div>
      <p className="spot-why">{o.why ? `${o.why[0].toUpperCase()}${o.why.slice(1)}.` : sentence(p)}</p>
      {o.xba != null && !o.trusted && (
        <p className="small muted spot-thin">Only {o.cell_n} community {o.cell_n === 1 ? "ball was" : "balls were"} hit like this one: too few to call it.</p>
      )}
      {o.xba != null && (
        <div className="hit-gauge" aria-label={`Hit chance ${pct(o.xba)}; it was ${hit ? "a hit" : "not a hit"}`}>
          <div className="hit-gauge-label small"><span>Hit chance</span><strong>{pct(o.xba)}</strong></div>
          <div className="hit-gauge-track">
            <i style={{ width: `${o.xba * 100}%` }} />
            <b style={{ left: `${o.xba * 100}%` }} />
          </div>
          <div className="hit-gauge-ends small muted"><span>sure out</span><span>{ballVerdict(p)}</span><span>sure hit</span></div>
        </div>
      )}
      <div className="spot-wpa small">
        <span>Swing <strong className={swing >= 0 ? "delta-up" : "delta-down"}>{signed(Math.round(swing * 100))}%</strong></span>
        {expected != null && <span className="muted">expected {signed(Math.round(expected * 100))}%</span>}
      </div>
      {o.alt && alt != null && (
        <div className="what-if">
          <button type="button" className="what-if-btn" aria-pressed={whatIf} onClick={() => setWhatIf((v) => !v)}>
            {whatIf ? "Back to what happened" : ask}
          </button>
          <div className="wp-compare" aria-label={`${who} win probability ${pct(whatIf ? alt : now)}`}>
            <div className="wp-compare-row">
              <span className="wp-compare-name">{whatIf ? "What if" : "Actual"}</span>
              <span className="wp-compare-track">
                <i style={{ width: `${(whatIf ? alt : now) * 100}%` }} className={whatIf ? "alt" : ""} />
                {whatIf && <b style={{ left: `${now * 100}%` }} title={`Actual: ${pct(now)}`} />}
              </span>
              <strong>{pct(whatIf ? alt : now)}</strong>
            </div>
            <div className="small muted">
              {whatIf
                ? <>{who} win probability would have been {pct(alt)} instead of {pct(now)} ({signed(Math.round((alt - now) * 100))}%).</>
                : <>{who} win probability after the play.</>}
            </div>
          </div>
        </div>
      )}
      {onWatch && (
        <button type="button" className="spot-watch" onClick={() => onWatch(p.event_num)}>▶ Watch it</button>
      )}
    </div>
  );
}

/** "+2.4" / "−1.0" */
function signedHits(v: number) {
  return `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(1)}`;
}

/** A batter whose hits strayed past chance, with the tag for which way. */
function BatterLuck({ b, mine }: { b: LuckRow & { char: string; team: Side }; mine: Side | null }) {
  return (
    <div>
      <span className={`ledger-tag ${b.verdict === "lucky" ? "up" : "down"}`}>{b.verdict === "lucky" ? "Charmed" : "Snakebit"}</span>
      <span className="team-dot" style={{ background: teamColor(mine, b.team) }} aria-hidden="true" />
      <strong>{b.char}</strong> <span className="muted">{b.hits} H on {b.xh.toFixed(1)} ± {b.sd.toFixed(1)} expected</span>
    </div>
  );
}

/** Hits against expected hits on balls in play, by team and by batter. Each is called
 *  lucky or unlucky only when it's two spreads (story.luck's sd) from expected. */
function LuckLedger({ detail }: { detail: GameDetail }) {
  const { teams, batters } = detail.story.luck;
  const mine = detail.game.my_side;
  const sides: Side[] = mine === "away" ? ["away", "home"] : ["home", "away"];
  const max = Math.max(1, ...sides.flatMap((s) => [teams[s].hits, teams[s].xh + teams[s].sd]));
  const lucky = batters.filter((b) => b.verdict === "lucky").slice(0, 2);
  const unlucky = batters.filter((b) => b.verdict === "unlucky").slice(-2).reverse();
  const name = (s: Side) => (mine === s ? "You" : detail.linescore[s].player);
  return (
    <div className="ledger">
      <h3>Luck ledger</h3>
      <p className="small muted ledger-sub">
        Hits on balls in play against what balls like them get in community games, give or take what chance alone
        moves it. Only twice that is called luck. The yardstick is community fielding, so against the CPU its defense
        counts as luck too.
      </p>
      <ul className="ledger-teams">
        {sides.map((s) => {
          const t = teams[s];
          const lo = Math.max(0, t.xh - t.sd), hi = t.xh + t.sd;
          return (
            <li key={s}>
              <div className="ledger-row-top">
                <span><span className="team-dot" style={{ background: teamColor(mine, s) }} aria-hidden="true" />{name(s)}</span>
                <span className="ledger-diff">{signedHits(t.diff)} <span className="muted">{t.verdict ?? "normal range"}</span></span>
              </div>
              <div className="ledger-track" aria-hidden="true">
                <span className="ledger-range" style={{ left: `${(lo / max) * 100}%`, width: `${((hi - lo) / max) * 100}%` }} />
                <i style={{ width: `${(t.hits / max) * 100}%`, background: teamColor(mine, s) }} />
                <b style={{ left: `${(t.xh / max) * 100}%` }} />
              </div>
              <div className="small muted">{t.hits} hits · {t.xh.toFixed(1)} ± {t.sd.toFixed(1)} expected on {t.balls} balls in play</div>
            </li>
          );
        })}
      </ul>
      <div className="ledger-batters small">
        {lucky.map((b) => <BatterLuck key={`${b.team}-${b.char}`} b={b} mine={mine} />)}
        {unlucky.map((b) => <BatterLuck key={`${b.team}-${b.char}`} b={b} mine={mine} />)}
        {!lucky.length && !unlucky.length && <p className="muted ledger-none">Every batter's hits were within chance's normal range.</p>}
      </div>
    </div>
  );
}

/** What were the odds? Luck against leverage for every ball in play, the play in the
 *  spotlight with its what-if, and the luck ledger. */
export function OddsPanel({ detail, selectedEvent, onWatch }: {
  detail: GameDetail;
  /** A play selected elsewhere on the page; the spotlight follows it when it has odds. */
  selectedEvent: number | null;
  onWatch?: (ev: number) => void;
}) {
  // Picking here only moves the spotlight: selecting page-wide would scroll the
  // play-by-play to the play.
  const [pick, setPick] = useState<number | null>(null);
  useEffect(() => { if (selectedEvent != null) setPick(selectedEvent); }, [selectedEvent]);
  const sides: Side[] = detail.game.my_side === "away" ? ["away", "home"] : ["home", "away"];
  const dots = useMemo<Dot[]>(() => detail.plays
    .filter((p) => p.odds && (p.odds.xba != null || p.odds.kind))
    .map((p) => ({ p, x: swingOf(detail, p), n: 1 / Math.max(p.odds!.p, 0.004), kind: p.odds!.kind })), [detail]);
  const byEv = useMemo(() => new Map(detail.plays.map((p) => [p.event_num, p])), [detail.plays]);
  const [whose, setWhose] = useState<"all" | Side>("all");
  const shown = whose === "all" ? dots : dots.filter((d) => d.p.batting_team === whose);
  // The top surprise leads; without one, the ball in play whose odds mattered most (odds.score).
  const top = detail.story.surprises[0];
  const best = useMemo(() => detail.plays.reduce<Play | undefined>(
    (a, p) => (p.odds?.xba != null && (p.odds.score ?? -1) > (a?.odds?.score ?? -1) ? p : a), undefined), [detail.plays]);
  const selected = pick != null ? byEv.get(pick) : undefined;
  const spot = selected?.odds ? selected : top ? byEv.get(top.event_num) : best;

  if (!dots.length) {
    return (
      <section className="panel">
        <div className="panel-head"><h2>What were the odds?</h2></div>
        <p className="muted">Odds need community baselines: run <code>rio sync-community</code> to see how likely each ball was to fall in.</p>
      </section>
    );
  }
  return (
    <section className="panel odds-panel" aria-label="What were the odds">
      <div className="panel-head">
        <h2>What were the odds?</h2>
        <div className="seg" role="group" aria-label="Whose balls in play">
          {(["all", ...sides] as const).map((k) => (
            <button key={k} type="button" aria-pressed={whose === k} onClick={() => setWhose(k)}>
              {k === "all" ? "Both" : detail.game.my_side === k ? "You" : detail.linescore[k].player}
            </button>
          ))}
        </div>
      </div>
      <p className="small muted odds-sub">
        Every ball in play by its chance of doing what it did (balls hit like it, across {detail.baseline.games.toLocaleString()} community
        games) and how far it moved the game. Odds of 1 in 10 or longer get called out. Click a mark for the story.
      </p>
      <div className="odds-grid">
        <LuckScatter detail={detail} dots={shown} activeEvent={spot?.event_num ?? null} onPick={setPick} />
        {spot?.odds
          ? <Spotlight detail={detail} p={spot} onWatch={onWatch} />
          : <div className="spotlight empty"><p className="muted">No play this game has odds to show.</p></div>}
      </div>
      {detail.story.surprises.length > 0 && (
        <ul className="surprise-chips" aria-label="Surprises">
          {detail.story.surprises.map((s) => (
            <li key={s.event_num}>
              <button type="button" className={`surprise-chip${spot?.event_num === s.event_num ? " active" : ""}`}
                      aria-pressed={spot?.event_num === s.event_num} onClick={() => setPick(s.event_num)}>
                <svg width="12" height="12" viewBox="-6 -6 12 12" aria-hidden="true"><KindShape kind={s.kind} r={4.3} /></svg>
                <span className="muted">{halfInning(s.inning, s.half)}</span> {s.batter}
                <span className="surprise-chip-n">{oneIn(s.p)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <LuckLedger detail={detail} />
    </section>
  );
}
