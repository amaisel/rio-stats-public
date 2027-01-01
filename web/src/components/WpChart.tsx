import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { GameDetail, Play } from "../api";
import { KIND_LABEL, oneIn, pct, signed } from "../format";
import { KindShape } from "./Surprise";

/** Win probability from your side's point of view (home's if you weren't playing).
 *  Dots mark the biggest swings; clicking the chart selects the play at that point. */
export function WpChart({
  detail,
  height = 240,
  selectedEvent,
  onSelectEvent,
}: {
  detail: GameDetail;
  height?: number;
  selectedEvent?: number | null;
  onSelectEvent?: (eventNum: number) => void;
}) {
  const mineIsAway = detail.game.my_side === "away";
  const label = detail.game.my_side ? "Your win probability" : `${detail.game.home_player} win probability`;
  const playByEv = new Map<number, Play>(detail.plays.map((p) => [p.event_num, p]));

  const data = detail.wp.map((p, i) => {
    const prevEv = i > 0 ? detail.wp[i - 1].event_num : null;
    const play = prevEv != null ? playByEv.get(prevEv) : p.event_num != null ? playByEv.get(p.event_num) : undefined;
    return {
      i,
      event_num: p.event_num,
      prev_event_num: prevEv,
      inning: p.inning,
      half: p.half,
      wp: mineIsAway ? 1 - p.home_wp : p.home_wp,
      play,
    };
  });

  const inningStarts = data
    .filter((d, i) => i === 0 || d.inning !== data[i - 1].inning || d.half !== data[i - 1].half)
    .filter((d) => d.half === 0)
    .map((d) => d.i);

  const topPlayNums = new Set(detail.top_plays.slice(0, 3).map((p) => p.event_num));
  const surpriseNums = new Set((detail.story.surprises ?? []).map((s) => s.event_num));

  // Map each play's ending state to the data index right after that PA
  const markers = data
    .filter((d) => d.prev_event_num != null && (topPlayNums.has(d.prev_event_num) || surpriseNums.has(d.prev_event_num)
      || d.prev_event_num === selectedEvent))
    .map((d) => {
      const p = playByEv.get(d.prev_event_num!)!;
      return { i: d.i, wp: d.wp, play: p, isSelected: d.prev_event_num === selectedEvent };
    });

  return (
    <figure style={{ margin: 0 }} aria-label={label}>
      <ResponsiveContainer width="100%" height={height}>
        <AreaChart
          data={data}
          margin={{ top: 10, right: 12, bottom: 0, left: -12 }}
          onClick={(state) => {
            if (!onSelectEvent || !state || state.activeTooltipIndex == null) return;
            const pt = data[state.activeTooltipIndex];
            if (!pt) return;
            // Right after a play, select that play; mid at-bat, the plate appearance in progress.
            const play = pt.play ?? (pt.event_num == null
              ? detail.plays[detail.plays.length - 1]
              : detail.plays.find((p) => p.event_num >= pt.event_num!));
            if (play) onSelectEvent(play.event_num);
          }}
        >
          <defs>
            <linearGradient id="wpFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--you)" stopOpacity={0.25} />
              <stop offset="100%" stopColor="var(--you)" stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="var(--line)" />
          <XAxis
            dataKey="i"
            type="number"
            domain={[0, data.length - 1]}
            ticks={inningStarts}
            tickFormatter={(i) => `${data[i]?.inning ?? ""}`}
            tick={{ fill: "var(--muted)", fontSize: 12 }}
            axisLine={{ stroke: "var(--line-strong)" }}
            tickLine={false}
          />
          <YAxis
            domain={[0, 1]}
            ticks={[0, 0.25, 0.5, 0.75, 1]}
            tickFormatter={(v) => pct(v)}
            tick={{ fill: "var(--muted)", fontSize: 12 }}
            axisLine={false}
            tickLine={false}
          />
          <ReferenceLine y={0.5} stroke="var(--line-strong)" strokeDasharray="4 4" />
          <Tooltip
            cursor={{ stroke: "var(--ink-2)", strokeWidth: 1 }}
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null;
              const d = payload[0].payload as (typeof data)[number];
              const p = d.play;
              const wpaVal = p ? (detail.game.my_side ? p.wpa_mine ?? 0 : p.wpa_home) : null;
              // After a half's last play this point is already in the next half; label the play's.
              const at = p ?? d;
              return (
                <div className="chart-tip">
                  <div className="tip-title">
                    {at.half === 0 ? "Top" : "Bottom"} {at.inning} · {pct(d.wp)}
                  </div>
                  {p ? (
                    <>
                      <div>{p.description}</div>
                      <div className="small muted">
                        Score {p.score_after[0]}–{p.score_after[1]}
                        {wpaVal != null ? ` · ${signed(Math.round(wpaVal * 100))}% win probability` : ""}
                      </div>
                      {p.odds?.kind && (
                        <div className="small"><strong>{KIND_LABEL[p.odds.kind]}, {oneIn(p.odds.p)}:</strong> {p.odds.why}</div>
                      )}
                    </>
                  ) : (
                    <div>{label}: {pct(d.wp)}</div>
                  )}
                </div>
              );
            }}
          />
          <Area
            type="stepAfter"
            dataKey="wp"
            stroke="var(--you)"
            strokeWidth={2.2}
            fill="url(#wpFill)"
            isAnimationActive={false}
          />
          {markers.map((m) => {
            const kind = m.play.odds?.kind && surpriseNums.has(m.play.event_num) ? m.play.odds.kind : null;
            return (
              <ReferenceDot
                key={m.play.event_num}
                x={m.i}
                y={m.wp}
                r={m.isSelected ? 6 : 4}
                fill={m.isSelected ? "var(--ink)" : "var(--you)"}
                stroke="var(--panel)"
                strokeWidth={1.8}
                shape={kind ? (props: { cx?: number; cy?: number }) => (
                  <g>
                    {m.isSelected && <circle cx={props.cx} cy={props.cy} r={10} fill="none" stroke="var(--ink)" strokeWidth={1.5} />}
                    <KindShape kind={kind} x={props.cx} y={props.cy} r={6} stroke="var(--panel)" strokeWidth={1.8} />
                  </g>
                ) : undefined}
              />
            );
          })}
        </AreaChart>
      </ResponsiveContainer>
      <figcaption className="small muted">
        {label} after each pitch · dots mark the three biggest swings{surpriseNums.size ? ", shapes the surprises" : ""}{" "}
        <details className="inline-about">
          <summary aria-label="How win probability is figured">ⓘ</summary>
          <span>
            Baseline: {detail.baseline.label}
            {detail.baseline.games ? ` (${detail.baseline.games.toLocaleString()} games)` : ""}
            {detail.baseline.scoring
              ? `. Scoring set to ${detail.baseline.scoring.label}: an inning starts worth ${detail.baseline.scoring.used.toFixed(2)} runs (online ${detail.baseline.scoring.pool.toFixed(2)}).`
              : "."}
          </span>
        </details>
      </figcaption>
    </figure>
  );
}
