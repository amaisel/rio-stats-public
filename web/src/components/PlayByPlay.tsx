import { useEffect, useRef, useState } from "react";
import type { GameDetail, Homer, InningHalf, Play, PlayState, Side } from "../api";
import { OUTCOME_LABEL, feet, oneIn, pct, signed } from "../format";
import { OddsBadge } from "./Surprise";

const VERB: Record<string, string> = {
  "1B": "singled", "2B": "doubled", "3B": "tripled", HR: "homered", BB: "walked", HBP: "was hit by a pitch",
  K: "struck out", OUT: "was retired", SF: "hit a sacrifice fly", SH: "laid down a sacrifice bunt",
  ROE: "reached on an error", FC: "reached on a fielder's choice",
};
const BASE = ["", "1st", "2nd", "3rd"];
const BIG_SWING = 0.1;
const MULTI_OUT = new Set(["Double play", "Triple play"]);

type Filter = "all" | "scoring" | "swings" | "surprises";

/** "Would have carried 322 ft; this park's fence is 282 ft there (Rio logged it hitting the stands at 279 ft)." */
function homerTitle(h: Homer): string {
  const own = h.fence != null ? `; this park's fence is ${feet(h.fence)} there` : "";
  if (h.label === "Inside-the-park") return `First bounced ${feet(h.impact)} out${own}`;
  return `Would have carried ${feet(h.distance)}${own} (Rio logged it hitting the stands at ${feet(h.impact)})`;
}

export function sentence(p: Play): string {
  const parts = [`${p.batter} ${p.how?.text ?? VERB[p.outcome] ?? p.outcome}.`];
  for (const m of p.moves) {
    if (m.to === "home") parts.push(`${m.char} scored.`);
    else if (m.to === "out") parts.push(`${m.char} out on the bases.`);
    else parts.push(`${m.char} to ${BASE[m.to]}.`);
  }
  if (p.after.outs - p.before.outs >= 2 && !MULTI_OUT.has(p.how?.label ?? "")) parts.push("Double play.");
  return parts.join(" ");
}

const PITCH_NAME: Record<string, string> = { ChangeUp: "Change", Charge: "Charge", Curve: "Curve" };

function chargeName(charge: string | null): string | null {
  if (!charge || charge === "N/A" || charge.startsWith("Unable")) return null;
  return charge;
}

/** One pitch in the sequence: type, charge, zone, star and swing, not only the result. */
function PitchChip({ p, k }: { p: Play; k: number }) {
  const pt = p.pitch_seq[k];
  if (pt.result === "Pickoff") {
    return (
      <span className="pitch pickoff" title="The pitcher threw to a base instead of pitching">
        <span className="count">{pt.balls}-{pt.strikes}</span> Pickoff throw
      </span>
    );
  }
  const charge = chargeName(pt.charge_type);
  const swing = pt.swing_type && pt.swing_type !== "None" ? pt.swing_type : null;
  const zone = pt.in_zone == null ? null : pt.in_zone ? "in the zone" : "out of the zone";
  const title = [
    pt.pitch_type && `${PITCH_NAME[pt.pitch_type] ?? pt.pitch_type} pitch`,
    charge && `${charge} charge`,
    zone,
    pt.star_pitch && "star pitch",
    swing && `${swing} swing`,
  ].filter(Boolean).join(" · ");
  return (
    <span className={`pitch${pt.star_pitch ? " star" : ""}${pt.in_zone === false ? " wide" : ""}`} title={title || undefined}>
      <span className="count">{pt.balls}-{pt.strikes}</span>
      {pt.star_pitch && <span className="pitch-star" aria-hidden="true">★</span>}
      {pt.pitch_type && <span className="pitch-kind">{PITCH_NAME[pt.pitch_type] ?? pt.pitch_type}</span>}
      {charge && <span className="pitch-kind">{charge}</span>}
      {swing && <span className="pitch-swing">{swing}</span>}
      {pt.in_zone === false && <span className="pitch-zone">wide</span>}
      {" "}{pitchLabel(p, k)}
    </span>
  );
}

/** What a pitch in the sequence was; the last one names how the PA ended ("Flyout"). */
export function pitchLabel(p: Play, k: number): string {
  const pt = p.pitch_seq[k];
  if (k === p.pitch_seq.length - 1 && pt.result === p.outcome && p.how?.label) return p.how.label;
  return OUTCOME_LABEL[pt.result] ?? pt.result;
}

/** The win probability to show: yours when you played, the home team's otherwise. */
function wpOf(detail: GameDetail, s: { home_wp: number }): number {
  return detail.game.my_side === "away" ? 1 - s.home_wp : s.home_wp;
}

function swingOf(detail: GameDetail, p: Play): number {
  return detail.game.my_side ? p.wpa_mine ?? 0 : p.wpa_home;
}

function sideColor(mySide: Side | null, side: Side): string {
  if (mySide == null) return side === "home" ? "var(--you)" : "var(--opp)";
  return mySide === side ? "var(--you)" : "var(--opp)";
}

/** Bases (filled = occupied) above three outs dots. */
export function Diamond({ state, changed }: { state: PlayState; changed?: { bases: boolean; outs: boolean } }) {
  const on = (bit: number) => Boolean(state.bases & bit);
  const who = (["1B", "2B", "3B"] as const)
    .filter((_, i) => on(1 << i))
    .map((b) => `${b} ${state.runners[b] ?? "runner"}`);
  const label = `${who.length ? who.join(", ") : "bases empty"}, ${state.outs} out${state.outs === 1 ? "" : "s"}`;
  const base = (x: number, y: number, filled: boolean) => (
    <rect x={x - 5} y={y - 5} width={10} height={10} transform={`rotate(45 ${x} ${y})`}
          className={filled ? "base on" : "base"} />
  );
  return (
    <svg className={`diamond${changed?.bases ? " bases-changed" : ""}`} viewBox="0 0 44 40" role="img" aria-label={label}>
      <title>{label}</title>
      {base(22, 8, on(2))}
      {base(11, 19, on(4))}
      {base(33, 19, on(1))}
      {[0, 1, 2].map((i) => (
        <circle key={i} cx={13 + i * 9} cy={34} r={3}
                className={`out-dot${i < state.outs ? " on" : ""}${changed?.outs && i < state.outs ? " new" : ""}`} />
      ))}
    </svg>
  );
}

function StateCell({ detail, state, prev }: { detail: GameDetail; state: PlayState; prev?: PlayState }) {
  const changed = prev && {
    bases: prev.bases !== state.bases,
    outs: prev.outs !== state.outs,
  };
  const scoreChanged = prev && (prev.score[0] !== state.score[0] || prev.score[1] !== state.score[1]);
  return (
    <span className="pbp-state">
      <Diamond state={state} changed={changed} />
      <span className={`pbp-score${scoreChanged ? " changed" : ""}`}>
        {state.score[0]}–{state.score[1]}
      </span>
      <span className="pbp-wp">{pct(wpOf(detail, state))}</span>
    </span>
  );
}

function SwingBar({ detail, p }: { detail: GameDetail; p: Play }) {
  const v = swingOf(detail, p);
  const beneficiary: Side = p.wpa_home >= 0 ? "home" : "away";
  const width = Math.min(50, Math.abs(v) * 100);
  return (
    <span className="pbp-swing" title={`${signed(Math.round(v * 100))}% win probability`}>
      <span className="pbp-swing-track">
        <i style={{
          width: `${width}%`,
          left: v >= 0 ? "50%" : `${50 - width}%`,
          background: sideColor(detail.game.my_side, beneficiary),
        }} />
      </span>
      <span className={v >= 0 ? "delta-up" : "delta-down"}>{signed(Math.round(v * 100))}%</span>
    </span>
  );
}

function HalfHeader({ detail, h }: { detail: GameDetail; h: InningHalf }) {
  const team = detail.linescore[h.batting_team].player;
  const before = wpOf(detail, { home_wp: h.home_wp_before });
  const after = wpOf(detail, { home_wp: h.home_wp_after });
  const d = Math.round((after - before) * 100);
  return (
    <div className="pbp-half">
      <span className="pbp-half-title">
        <span className="team-dot" style={{ background: sideColor(detail.game.my_side, h.batting_team) }} />
        {h.half === 0 ? "Top" : "Bottom"} {h.inning}: {team} batting
      </span>
      <span className="pbp-half-line">
        {h.runs} R, {h.hits} H · {h.score_before[0]}–{h.score_before[1]} to {h.score_after[0]}–{h.score_after[1]}
        {" · "}
        <span className={d >= 0 ? "delta-up" : "delta-down"}>{signed(d)}%</span>
      </span>
    </div>
  );
}

function Details({ p, onWatch }: { p: Play; onWatch?: (eventNum: number) => void }) {
  const c = p.contact;
  return (
    <div className="pbp-details">
      {onWatch && (
        <button type="button" className="link-button small watch-link" onClick={() => onWatch(p.event_num)}>▶ Watch this play</button>
      )}
      <span className="pbp-pitches" aria-label="Pitch sequence">
        {p.pitch_seq.map((_, i) => <PitchChip key={i} p={p} k={i} />)}
      </span>
      {c && (
        <span className="small muted">
          {[
            c.contact_type && `${c.contact_type} contact`,
            c.swing_type && c.swing_type !== "None" && `${c.swing_type} swing`,
            c.ball_power != null && `power ${Math.round(c.ball_power)}`,
            c.launch_angle != null && `${Math.round(c.launch_angle)}° launch`,
            c.distance != null && feet(c.distance),
          ].filter(Boolean).join(" · ")}
        </span>
      )}
      {p.odds?.xba != null && (
        <span className="small muted">
          Hit chance {pct(p.odds.xba)}{p.odds.why ? ` · ${p.odds.why}` : ""}{p.odds.kind ? ` (${oneIn(p.odds.p)})` : ""}
        </span>
      )}
      {p.odds?.xba == null && p.odds?.why && <span className="small muted">{p.odds.why} ({oneIn(p.odds.p)})</span>}
      {p.steals.map((st, i) => (
        <span key={i} className="small">
          {st.char} {st.caught ? "was caught stealing" : "stole"} {st.to_base === 4 ? "home" : BASE[st.to_base]} earlier in the at-bat
        </span>
      ))}
    </div>
  );
}

export function PlayByPlay({
  detail,
  selectedEvent,
  onSelectEvent,
  onWatch,
}: {
  detail: GameDetail;
  selectedEvent: number | null;
  onSelectEvent: (eventNum: number) => void;
  onWatch?: (eventNum: number) => void;
}) {
  const [filter, setFilter] = useState<Filter>("all");
  const rowRefs = useRef(new Map<number, HTMLLIElement>());

  const pendingScroll = useRef(false);

  const keep = (p: Play) =>
    filter === "all" || (filter === "scoring" ? p.runs > 0 : filter === "surprises" ? Boolean(p.odds?.kind)
      : Math.abs(p.wpa_home) >= BIG_SWING);
  const hasOdds = detail.plays.some((p) => p.odds?.kind);

  // A new selection (from the chart, a swing, or a ball in play) is revealed even if the
  // current filter hides it; changing the filter afterwards leaves the selection alone.
  useEffect(() => {
    if (selectedEvent == null) return;
    pendingScroll.current = true;
    if (!rowRefs.current.has(selectedEvent)) setFilter("all");
  }, [selectedEvent]);

  useEffect(() => {
    if (!pendingScroll.current || selectedEvent == null) return;
    const row = rowRefs.current.get(selectedEvent);
    if (!row) return;
    pendingScroll.current = false;
    row.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });

  const halves = detail.innings.map((h) => ({
    h,
    plays: detail.plays.filter((p) => p.inning === h.inning && p.half === h.half && keep(p)),
  })).filter((x) => x.plays.length > 0);
  const [away, home] = [detail.linescore.away.player, detail.linescore.home.player];
  const wpLabel = detail.game.my_side ? "your win probability" : `${home}'s win probability`;

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Play-by-play</h2>
        <div className="seg" role="group" aria-label="Which plays">
          {([["all", "All plays"], ["scoring", "Scoring plays"], ["swings", "Big swings"], ["surprises", "Surprises"]] as const)
            .filter(([k]) => k !== "surprises" || hasOdds).map(([k, l]) => (
            <button key={k} type="button" aria-pressed={filter === k} onClick={() => setFilter(k)}>{l}</button>
          ))}
        </div>
      </div>
      <div className="pbp-legend small muted">
        Before and after each play: bases and outs, score ({away}–{home}), {wpLabel}.
        Click a play for its pitches.
      </div>
      {detail.pitch_line && <p className="pitch-line">{detail.pitch_line}</p>}
      {halves.length === 0 && <p className="muted">No plays match.</p>}
      {halves.length > 0 && (
        <div className="pbp-cols" aria-hidden="true">
          <span>Play</span><span>Before</span><span /><span>After</span><span>Swing</span>
        </div>
      )}
      {halves.map(({ h, plays }) => (
        <div className="pbp-group" key={`${h.inning}-${h.half}`}>
          <HalfHeader detail={detail} h={h} />
          <ol className="pbp-list">
            {plays.map((p) => {
              const selected = selectedEvent === p.event_num;
              return (
                <li
                  key={p.event_num}
                  ref={(el) => { if (el) rowRefs.current.set(p.event_num, el); else rowRefs.current.delete(p.event_num); }}
                  className={`pbp-row${selected ? " selected" : ""}${p.runs > 0 ? " scoring" : ""}`}
                >
                  <button type="button" className="pbp-main" aria-expanded={selected} onClick={() => onSelectEvent(p.event_num)}>
                    <span className="pbp-play">
                      <span className="pbp-who">
                        <span className="team-dot" style={{ background: sideColor(detail.game.my_side, p.batting_team) }} />
                        <strong>{p.batter}</strong> <span className="muted">vs {p.pitcher}</span>
                      </span>
                      <span className="pbp-text">
                        {sentence(p)}
                        {p.odds?.kind && <> <OddsBadge kind={p.odds.kind} p={p.odds.p} /></>}
                        {p.homer && p.homer.parks > 0 && (
                          <span className="muted small" title={homerTitle(p.homer)}>
                            {" "}· {p.homer.label === "Inside-the-park" ? p.homer.label
                              : `${p.homer.label ? `${p.homer.label} · ` : ""}gone in ${p.homer.gone_in} of ${p.homer.parks} parks`}
                          </span>
                        )}
                      </span>
                    </span>
                    <span className="pbp-states">
                      <StateCell detail={detail} state={p.before} />
                      <span className="pbp-arrow" aria-hidden="true">→</span>
                      <StateCell detail={detail} state={p.after} prev={p.before} />
                    </span>
                    <SwingBar detail={detail} p={p} />
                  </button>
                  {selected && <Details p={p} onWatch={onWatch} />}
                </li>
              );
            })}
          </ol>
        </div>
      ))}
    </section>
  );
}
