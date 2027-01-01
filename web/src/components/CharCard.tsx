import { Link } from "react-router-dom";
import type { CharSummary, FormGame, HitStreak, Whose } from "../api";
import { ip, num, rate, shortDate, streakNote, wpa } from "../format";
import { MIN_OUTS } from "../sample";

/** What kind of player the numbers say this is, against the league in your games. Rates
 *  are the regressed ones, so a few lucky games don't earn a tag. */
function archetypes(c: CharSummary, streak: HitStreak | undefined): { key: string; label: string; title?: string }[] {
  const out: { key: string; label: string; title?: string }[] = [];
  // The server flags a streak Hot or Cold when it is unlikely at the character's own rate. The streaks come
  // from your games, so only your side's cards get them.
  const mineOnly = "Hot and Cold are judged from your own games, so they show only on your side's cards.";
  if (streak?.hot) out.push({ key: "hot", label: `Hot · ${streak.current} straight`, title: `${streakNote(streak)} ${mineOnly}` });
  else if (streak?.cold) out.push({ key: "cold", label: `Cold · ${streak.hitless} hitless`, title: `${streakNote(streak)} ${mineOnly}` });
  const reg = c.regressed, lg = c.lg;
  if (reg.HR_rate != null && lg.HR_rate && reg.HR_rate >= 1.5 * lg.HR_rate) out.push({ key: "slugger", label: "Slugger" });
  if (reg.OBP != null && lg.OBP != null && reg.OBP >= lg.OBP + 0.05) out.push({ key: "obp", label: "On-base machine" });
  // Total production, not hitting relative to leverage: a clutch stat would adjust for the situation.
  if (c.wpa.batting >= 0.5) {
    out.push({ key: "gamechanger", label: "Game changer",
               title: "At least 0.5 total win probability added by batting. That counts all the production, not a leverage-adjusted clutch stat." });
  }
  const p = c.pitching;
  // ERA at most 80% of the league's, after regression (an ERA- of 80 or better).
  if (p && p.outs >= 27 && reg.ERA != null && lg.ERA != null && reg.ERA <= 0.8 * lg.ERA) out.push({ key: "ace", label: "Ace" });
  return out;
}

function FormBars({ form }: { form: FormGame[] }) {
  const max = Math.max(3, ...form.map((f) => f.H));
  return (
    <div className="form-bars" role="img" aria-label={`Hits in the last ${form.length} games: ${form.map((f) => f.H).join(", ")}`}>
      {form.map((f) => (
        <Link key={f.game_id} to={`/games/${f.game_id}`} className="form-bar"
              title={`${shortDate(f.date)}: ${f.H}-for-${f.AB}${f.HR ? `, ${f.HR} HR` : ""}${f.RBI ? `, ${f.RBI} RBI` : ""}`}>
          {f.HR > 0 && <b aria-hidden="true" />}
          <i className={f.H ? "" : "zero"} style={{ height: f.H ? `${(f.H / max) * 78}%` : undefined }} />
        </Link>
      ))}
    </div>
  );
}

/** `walks`: whether anyone on the page has walked; without any, OBP is just AVG and the
 *  slash line drops it (sample.hasWalks). */
export function CharCard({ c, whose, walks, streak }: { c: CharSummary; whose: Whose; walks: boolean; streak?: HitStreak }) {
  const b = c.batting;
  // A few innings of relief aren't worth a line on a hitter's card; the Pitching page has them.
  const p = c.pitching && c.pitching.outs >= MIN_OUTS ? c.pitching : null;
  const tags = archetypes(c, streak);
  return (
    <li className="ccard">
      <div className="ccard-top">
        <Link to={`/characters/${encodeURIComponent(c.char)}?side=${whose}`} className="ccard-name">{c.char}</Link>
        <span className="ccard-g">{c.games} G · {b.PA} PA</span>
      </div>
      {tags.length > 0 && (
        <div className="ccard-tags">{tags.map((t) => <span key={t.key} className={`ctag ctag-${t.key}`} title={t.title}>{t.label}</span>)}</div>
      )}
      {/* The card is for scanning: HR, WPA and the community comparison are in the Table view. */}
      <div className="ccard-line">
        <span className="ccard-slash" title={walks ? "AVG / OBP / SLG" : "AVG / SLG (no walks yet, so OBP is the same as AVG)"}>{rate(b.AVG)}<span>/</span>{walks && <>{rate(b.OBP)}<span>/</span></>}{rate(b.SLG)}</span>
        <span className="ccard-wrc" title="Runs created vs. the league in your games, park-adjusted; 100 = average">
          <span className="muted">wRC+</span> {b.wRC_plus == null ? "—" : Math.round(b.wRC_plus)}</span>
      </div>
      {p && (
        <div className="ccard-pitch">
          <span className="muted">Pitching</span> {ip(p.outs)} IP · {num(p.ERA)} ERA · {p.K} K · <span className={c.wpa.pitching >= 0 ? "delta-up" : "delta-down"}>{wpa(c.wpa.pitching)}</span>
        </div>
      )}
      {c.form && c.form.length > 0 && (
        <div className="ccard-form">
          <span className="muted small">Last {c.form.length}</span>
          <FormBars form={c.form} />
        </div>
      )}
    </li>
  );
}
