import { useState } from "react";
import { ChartTip, useWidth } from "./hooks";
import { tint } from "./colors";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// Ordinal steps of one hue (more = darker); the lightest still clears the surface.
const STEPS = [25, 45, 65, 82, 100];

export interface HeatDay {
  date: string;
  /** Intensity: a value (amounts) or a share 0..100 (overall completion). null = nothing. */
  value: number | null;
  /** met | partial | missed | pending | rest | none | before | null */
  state?: string | null;
}

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** A calendar of days: weeks left to right, weekdays top to bottom, so both streaks and weekly
 *  habits show. Two modes:
 *   - "state": met = full habit colour, missed = an empty cell with an outline, rest = a small dot,
 *     before the habit started = blank (status is the cell's shape and fill, not only its hue);
 *   - "value": one hue in five steps by quantile of the values, with a scale legend.
 *  `weekStart` 0 = Monday rows first, 6 = Sunday. */
export function Heatmap({
  days,
  mode,
  color,
  format,
  label,
  weekStart = 0,
  cellMax = 20,
  logged = false,
}: {
  days: HeatDay[];
  mode: "state" | "value";
  color: string;
  format: (d: HeatDay) => string;
  label: string;
  weekStart?: number;
  cellMax?: number;
  /** state mode without a target: the legend says logged / not logged. */
  logged?: boolean;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<{ d: HeatDay; x: number; y: number } | null>(null);
  if (!days.length) return null;
  const byDate = new Map(days.map((d) => [d.date, d]));
  const anyPartial = days.some((d) => d.state === "partial");
  const anyAway = days.some((d) => d.state === "away");
  const start = new Date(days[0].date + "T00:00:00");
  const end = new Date(days[days.length - 1].date + "T00:00:00");
  const first = new Date(start);
  const dow = (d: Date) => (d.getDay() + 6) % 7; // Monday = 0
  first.setDate(first.getDate() - ((dow(first) - weekStart + 7) % 7));
  const cells: { date: Date; key: string; week: number; row: number }[] = [];
  for (let d = new Date(first), i = 0; d <= end; d.setDate(d.getDate() + 1), i++) {
    cells.push({ date: new Date(d), key: iso(d), week: Math.floor(i / 7), row: i % 7 });
  }
  const weeks = (cells[cells.length - 1]?.week ?? 0) + 1;
  const vals = days.map((d) => d.value).filter((v): v is number => v != null && v > 0).sort((a, b) => a - b);
  const q = (p: number) => vals[Math.min(vals.length - 1, Math.floor(p * vals.length))] ?? 0;
  const cuts = [q(0.2), q(0.4), q(0.6), q(0.8)];
  const step = (v: number | null) => (v == null || v <= 0 ? -1 : cuts.filter((c) => v > c).length);
  const left = 32;
  const top = 18;
  const cell = Math.max(7, Math.min(cellMax, Math.floor((width - left) / weeks) - 2));
  const pitch = cell + 2;
  const height = top + pitch * 7 + 2;
  const rowNames = [...DAYS.slice(weekStart), ...DAYS.slice(0, weekStart)];
  const fill = (s: number) => `color-mix(in srgb, ${color} ${STEPS[s]}%, var(--mom-surface))`;

  return (
    <div ref={ref} className="mom-chart" style={{ minHeight: height + 30 }}>
      <svg width={width} height={height} role="img" aria-label={label} onPointerLeave={() => setHover(null)}>
        {rowNames.map((d, i) =>
          i % 2 === 0 ? (
            <text key={d} x={left - 8} y={top + i * pitch + cell / 2} dy="0.32em" textAnchor="end" className="mom-chart-tick">
              {d}
            </text>
          ) : null,
        )}
        {cells
          .filter((c) => c.row === 0 && (c.date.getDate() <= 7 || (c.week === 0 && c.date.getDate() <= 20)))
          .map((c) => (
            <text key={c.key} x={left + c.week * pitch} y={top - 6} className="mom-chart-tick">
              {MONTHS[c.date.getMonth()]}
            </text>
          ))}
        {cells.map((c) => {
          const d = byDate.get(c.key);
          if (!d) return null;
          const x = left + c.week * pitch;
          const y = top + c.row * pitch;
          const on = hover?.d.date === c.key;
          const enter = () => setHover({ d, x, y });
          if (mode === "state") {
            const st = d.state;
            if (st === "before") return null;
            if (st === "away")
              return <rect key={c.key} x={x + cell * 0.2} y={y + cell * 0.42} width={cell * 0.6} height={cell * 0.16} rx={1} style={{ fill: "var(--mom-muted-mark)" }} onPointerEnter={enter} className="mom-heat-cell" />;
            if (st === "rest")
              return <circle key={c.key} cx={x + cell / 2} cy={y + cell / 2} r={1.6} style={{ fill: "var(--mom-muted-mark)" }} onPointerEnter={enter} className="mom-heat-cell" />;
            const met = st === "met" || (st == null && (d.value ?? 0) > 0);
            const partly = st === "partial";
            const missed = st === "missed";
            return (
              <rect
                key={c.key}
                x={x + 0.5}
                y={y + 0.5}
                width={cell - 1}
                height={cell - 1}
                rx={2.5}
                style={{
                  fill: met ? color : partly ? tint(color) : st === "pending" && (d.value ?? 0) > 0 ? fill(0) : "var(--mom-empty-cell)",
                  stroke: missed ? "var(--mom-line-strong)" : st === "pending" ? color : partly ? color : "none",
                }}
                strokeWidth={1}
                strokeDasharray={st === "pending" ? "2 2" : undefined}
                className={`mom-heat-cell ${on ? "on" : ""}`}
                onPointerEnter={enter}
              />
            );
          }
          const s = step(d.value);
          return (
            <rect
              key={c.key}
              x={x}
              y={y}
              width={cell}
              height={cell}
              rx={2.5}
              style={{ fill: s < 0 ? "var(--mom-empty-cell)" : fill(s) }}
              className={`mom-heat-cell ${on ? "on" : ""}`}
              onPointerEnter={enter}
            />
          );
        })}
      </svg>
      <div className="mom-heat-scale" aria-hidden>
        {mode === "state" ? (
          <>
            <span className="mom-heat-swatch" style={{ background: color }} /> <span className="mom-muted">{logged ? "logged" : "met"}</span>
            {anyPartial && (
              <>
                <span className="mom-heat-swatch" style={{ background: tint(color), border: `1px solid ${color}` }} /> <span className="mom-muted">partly met</span>
              </>
            )}
            <span className="mom-heat-swatch mom-heat-missed" /> <span className="mom-muted">{logged ? "not logged" : "missed"}</span>
            <span className="mom-heat-dot" /> <span className="mom-muted">day off</span>
            {anyAway && (
              <>
                <span className="mom-heat-dash" /> <span className="mom-muted">away</span>
              </>
            )}
            <span className="mom-heat-swatch mom-heat-pending" style={{ borderColor: color }} /> <span className="mom-muted">today, open</span>
          </>
        ) : (
          <>
            <span className="mom-muted">Less</span>
            <span className="mom-heat-swatch" style={{ background: "var(--mom-empty-cell)" }} />
            {STEPS.map((p, i) => (
              <span key={p} className="mom-heat-swatch" style={{ background: fill(i) }} />
            ))}
            <span className="mom-muted">More</span>
          </>
        )}
      </div>
      {hover && (
        <ChartTip x={hover.x} y={hover.y - 10} width={width}>
          <strong>{format(hover.d)}</strong>
          <span>{new Date(hover.d.date + "T00:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" })}</span>
        </ChartTip>
      )}
    </div>
  );
}
