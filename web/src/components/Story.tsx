import { Link } from "react-router-dom";
import type { GameContext, GameDetail, Moment, Side, Star } from "../api";
import { KIND_LABEL, halfInning, oneIn, recordValue, shortDate, signed, wpa } from "../format";
import { EXCITE_TITLE, ExciteMeter } from "./ExciteMeter";
import { Medal } from "./Medal";
import { KindShape } from "./Surprise";

const STAR_LABEL = ["First star", "Second star", "Third star"];

type Unlock = NonNullable<GameContext["feats"]>[number] & { n: number; chars: string[] };

/** What a feat line says after its name: the play for a one-off, who for a repeat. */
function unlockDetail(f: Unlock): string {
  if (f.n > 1) return f.chars.join(", ");
  return [f.detail?.includes(f.char ?? "\u0000") ? null : f.char, f.detail].filter(Boolean).join(", ");
}

function teamName(detail: GameDetail, team: Side) {
  return detail.game.my_side === team ? "You" : detail.linescore[team].player;
}

function teamColor(detail: GameDetail, team: Side) {
  const mine = detail.game.my_side;
  return mine == null ? (team === "home" ? "var(--you)" : "var(--opp)") : team === mine ? "var(--you)" : "var(--opp)";
}

function StarCard({ star, rank, detail }: { star: Star; rank: number; detail: GameDetail }) {
  return (
    <li className="star-card">
      <div className="star-rank" aria-hidden="true">{"★".repeat(3 - rank)}<span className="dim">{"★".repeat(rank)}</span></div>
      <div className="star-label">{STAR_LABEL[rank]}</div>
      <div className="star-name">
        <Link to={`/characters/${encodeURIComponent(star.char)}`}>{star.char}</Link>
      </div>
      <div className="star-team">
        <span className="team-dot" style={{ background: teamColor(detail, star.team) }} aria-hidden="true" />
        {teamName(detail, star.team)} · <span className={star.wpa >= 0 ? "delta-up" : "delta-down"}>{wpa(star.wpa)} WPA</span>
      </div>
      {star.lines.map((l) => <div key={l} className="star-line">{l}</div>)}
    </li>
  );
}

/** The game in a handful of plays, in order: big swings, long odds, the walk-off.
 *  Each card's edge takes the color of the team the play helped. */
function MomentStrip({ detail, onSelectEvent, onPlayReel }: {
  detail: GameDetail;
  onSelectEvent?: (eventNum: number) => void;
  onPlayReel?: () => void;
}) {
  const moments = detail.story.moments ?? [];
  if (!moments.length) return null;
  const mine = detail.game.my_side;
  const forViewer = (m: Moment) => (mine === "away" ? -m.wpa_home : m.wpa_home);
  return (
    <div className="moments">
      <div className="moments-head">
        <h3>Key moments</h3>
        {onPlayReel && (
          <button type="button" className="reel-btn" onClick={onPlayReel}>
            <span aria-hidden="true">▶</span> Play the highlights
          </button>
        )}
      </div>
      <ol className="moment-strip">
        {moments.map((m) => {
          const v = forViewer(m);
          const helped: Side = m.wpa_home >= 0 ? "home" : "away";
          const kind = m.kinds.find((k) => k !== "swing" && k !== "walk_off") ?? null;
          const body = (
            <>
              <span className="moment-when">
                {halfInning(m.inning, m.half)}
                {m.kinds.includes("walk_off") && <span className="moment-tag gold">Walk-off</span>}
                {kind && (
                  <span className={`moment-tag k-${kind}`} title={KIND_LABEL[kind]}>
                    <svg width="10" height="10" viewBox="-5 -5 10 10" aria-hidden="true"><KindShape kind={kind} r={3.6} fill="currentColor" /></svg>
                    {m.p != null ? oneIn(m.p) : KIND_LABEL[kind]}
                  </span>
                )}
              </span>
              <span className="moment-title">{m.title}</span>
              <span className="moment-foot">
                <span className={v >= 0 ? "delta-up" : "delta-down"}>{signed(Math.round(v * 100))}%</span>
                <span className="muted">{kind ? KIND_LABEL[kind].toLowerCase() : m.kinds.includes("walk_off") ? "game over" : "swing"}</span>
              </span>
            </>
          );
          return (
            <li key={m.event_num} className="moment" style={{ ["--edge" as string]: teamColor(detail, helped) }}>
              {onSelectEvent
                ? <button type="button" className="moment-btn" onClick={() => onSelectEvent(m.event_num)}
                          title="Watch it in the replay">{body}</button>
                : <div className="moment-btn">{body}</div>}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** The recap's lede: headline, what mattered, the key moments, three stars, and what
 *  this game unlocked. */
export function GameStoryPanel({ detail, context, onSelectEvent, onPlayReel, showHeadline = true }: {
  detail: GameDetail;
  context: GameContext | null;
  onSelectEvent?: (eventNum: number) => void;
  onPlayReel?: () => void;
  /** Off when the page already shows the headline (the game page's caption bar). */
  showHeadline?: boolean;
}) {
  const s = detail.story;
  const mine = detail.game.my_side;
  // Their mundane feats (a complete game) aren't highlights.
  const theirFeats = s.feats.filter((f) => mine && f.team !== mine && f.kind !== "dubious" && f.key !== "complete_game");
  // A feat earned twice in a game is one line (×2, both names), its first instance the one to watch.
  const unlocked = Object.values((context?.feats ?? []).reduce<Record<string, Unlock>>((acc, f) => {
    const u = (acc[f.key] ??= { ...f, n: 0, chars: [] });
    u.n += 1;
    u.first ||= f.first;
    if (f.char && !u.chars.includes(f.char)) u.chars.push(f.char);
    return acc;
  }, {}));
  const records = context?.records ?? [];
  const pick = (ev: number | null) => (ev != null && onSelectEvent ? () => onSelectEvent(ev) : undefined);

  return (
    <section className="panel story" aria-label="Game story">
      <div className="story-kicker">
        <span className="kicker-text">{detail.game.quitter ? "Called early" : "How it went"}</span>
        <span className="excite" title={`${EXCITE_TITLE} Unadjusted: ${s.excitement.value.toFixed(2)} over ${detail.game.innings_played} innings.`}>
          <span className="excite-label">{s.excitement.label}</span>
          <ExciteMeter level={s.excitement.level} />
          <span className="muted">
            {s.excitement.adjusted.toFixed(2)}
            {context ? ` · #${context.excitement_rank} of ${context.career_games}` : ""}
          </span>
        </span>
      </div>
      {showHeadline && <h2 className="headline">{s.headline}</h2>}
      {/* The first note (the turning point, when there is one) leads; the rest are bullets. */}
      {s.notes.length > 0 && <p className="story-notes">{s.notes[0]}</p>}
      {s.notes.length > 1 && (
        <ul className="story-bullets">{s.notes.slice(1).map((n) => <li key={n}>{n}</li>)}</ul>
      )}
      {s.tags.length > 0 && (
        <div className="tags">
          {s.tags.map((t) => <span key={t.key} className={`tag tag-${t.key}`}>{t.label}</span>)}
        </div>
      )}

      <MomentStrip detail={detail} onSelectEvent={onSelectEvent} onPlayReel={onPlayReel} />

      {s.stars.length > 0 && (
        <ol className="stars" aria-label="Three stars of the game">
          {s.stars.map((st, i) => <StarCard key={`${st.team}-${st.char}`} star={st} rank={i} detail={detail} />)}
        </ol>
      )}

      {(unlocked.length > 0 || records.length > 0) && (
        <div className="unlocked">
          <h3>Unlocked this game</h3>
          <ul className="unlock-list">
            {records.map((r) => (
              <li key={r.key} className="unlock record">
                <span className="record-icon" aria-hidden="true">#1</span>
                <span>
                  <strong>{r.extends ? "Record extended" : "New record"}: {r.name}</strong>
                  <span className="muted"> · {r.char ? `${r.char}, ` : ""}{recordValue(r.value, r.format)}
                    {!r.extends && <> (was {recordValue(r.prev.value, r.format)}{r.prev.char ? ` by ${r.prev.char}` : ""}, {shortDate(r.prev.date)})</>}
                    {!r.standing && " · since broken"}</span>
                </span>
              </li>
            ))}
            {unlocked.map((f) => {
              const onClick = pick(f.event_num);
              const body = (
                <>
                  <Medal code={f.key} kind={f.kind} size={36} />
                  <span>
                    <strong>{f.name}</strong>{f.n > 1 && <> ×{f.n}</>}{f.first && <span className="first-badge">First ever</span>}
                    {unlockDetail(f) && <span className="muted"> · {unlockDetail(f)}</span>}
                  </span>
                </>
              );
              return (
                <li key={f.key} className={`unlock${f.kind === "dubious" ? " dubious" : ""}`}>
                  {onClick ? <button type="button" className="unlock-btn" onClick={onClick}>{body}</button> : body}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {theirFeats.length > 0 && (
        <p className="small muted their-feats">
          {detail.linescore[theirFeats[0].team].player}'s highlights:{" "}
          {theirFeats.map((f, i) => (
            <span key={`${f.key}-${i}`}>
              {i > 0 && " · "}
              {pick(f.event_num)
                ? <button type="button" className="link-button" onClick={pick(f.event_num)}>{f.name}{f.char ? ` (${f.char})` : ""}</button>
                : <>{f.name}{f.char ? ` (${f.char})` : ""}</>}
            </span>
          ))}
        </p>
      )}
    </section>
  );
}
