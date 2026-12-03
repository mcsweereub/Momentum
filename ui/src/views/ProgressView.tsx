import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { ACCENT, ChartCard, DataTable, Heatmap, LineChart, MUTED, Sparkline, StatTile, slot, type HeatDay } from "../charts";
import { addDays, longDate, plural } from "../format";
import type { ProgressRow } from "../types";
import { ErrorNote, PageHead, RangePicker, StateDots, rangeFrom, type RangeKey } from "../ui";

export function ProgressView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [range, setRange] = useState<RangeKey>("90d");
  const from = rangeFrom(range, shell.today);
  const { data, error, loading } = useLoad(() => api.progress(from), [from, shell.version]);
  if (!data) return <ErrorNote error={error} />;
  const c = data.consistency;
  const rows = data.habits;
  const onStreak = rows.filter((r) => r.streak > 0);
  const top = [...rows].sort((a, b) => b.streak - a.streak)[0];
  const weeks = data.weeks.filter((w) => w.pct != null);
  // the calendar starts at the first day with anything due, so "All" doesn't draw empty years
  const dayKeys = Object.keys(data.days).sort();
  const calFrom = dayKeys[0] && dayKeys[0] > data.range.from ? dayKeys[0] : data.range.from;
  const calDays: HeatDay[] = [];
  for (let d = calFrom; d <= data.range.to; d = addDays(d, 1)) calDays.push({ date: d, value: data.days[d]?.pct ?? null });

  return (
    <div className={loading ? "is-loading" : ""}>
      <PageHead title="Progress" sub="How consistent you've been, across every habit.">
        <RangePicker value={range} onChange={setRange} />
      </PageHead>
      <ErrorNote error={error} />
      <div className="mom-kpis mom-kpis-4">
        <StatTile label="Targets met" value={c.pct == null ? "–" : `${Math.round(c.pct)}%`} note={`${c.met}${c.partial ? ` (+${c.partial} partly)` : ""} of ${c.met + c.partial + c.missed} results${c.partial ? "; partly counts half" : " (days and weeks)"}`} trend={weeks.slice(-12).map((w) => w.pct)} />
        <StatTile label="On a streak" value={`${onStreak.length} of ${rows.length}`} note="habits whose last result was met" />
        <StatTile label="Longest current streak" value={top && top.streak ? plural(top.streak, top.streak_unit) : "–"} note={top && top.streak ? top.habit.name : undefined} />
        <StatTile label="Entries" value={data.entries.toLocaleString("en-GB")} note="logged in this period" />
      </div>
      <div className="mom-grid-2">
        <ChartCard
          title="Targets met each week"
          caption="Across all daily and weekly habits: the share of results that week that met their target (partly met counts half)."
          table={
            <DataTable
              rows={[...weeks].reverse()}
              columns={[
                { label: "Week of", value: (w) => longDate(w.start) },
                { label: "Met", value: (w) => w.met, num: true },
                { label: "Partly", value: (w) => w.partial, num: true },
                { label: "Missed", value: (w) => w.missed, num: true },
                { label: "Share met", value: (w) => `${Math.round(w.pct ?? 0)}%`, num: true },
              ]}
            />
          }
        >
          {weeks.length ? (
            <LineChart
              labels={weeks.map((w) => w.label)}
              details={weeks.map((w) => `Week of ${longDate(w.start)} · ${w.met} met${w.partial ? `, ${w.partial} partly` : ""}, ${w.missed} missed`)}
              series={[{ id: "w", label: "Targets met", color: ACCENT, values: weeks.map((w) => w.pct), area: true }]}
              refs={[{ value: 80, label: "80%", color: MUTED }]}
              unit="percent"
              format={(v) => `${Math.round(v)}%`}
              label="Share of targets met each week"
            />
          ) : (
            <p className="mom-muted">No finished days or weeks yet.</p>
          )}
        </ChartCard>
        <ChartCard
          title="Every day"
          caption="The share of that day's daily habits whose target was met; darker = more."
          table={
            <DataTable
              rows={dayKeys.slice().reverse().map((d) => ({ d, ...data.days[d] }))}
              columns={[
                { label: "Day", value: (r) => longDate(r.d) },
                { label: "Met", value: (r) => `${r.met}${r.partial ? ` (+${r.partial} partly)` : ""} of ${r.due}`, num: true },
              ]}
            />
          }
        >
          <Heatmap days={calDays} mode="value" color={ACCENT} weekStart={shell.weekStart} cellMax={22} label="Daily completion" format={(d) => (d.value == null ? "nothing due" : `${data.days[d.date].met} of ${data.days[d.date].due} met${data.days[d.date].partial ? `, ${data.days[d.date].partial} partly` : ""}`)} />
        </ChartCard>
      </div>
      <ChartCard
        title="By habit"
        caption="Each habit's share of targets met in this period, highest first, with its consistency trend and its last 14 results."
        table={
          <DataTable
            rows={rows}
            columns={[
              { label: "Habit", value: (r) => r.habit.name },
              { label: "Target", value: (r) => r.target_words },
              { label: "Met", value: (r) => (r.consistency.pct == null ? "–" : `${Math.round(r.consistency.pct)}%`), num: true },
              { label: "Results", value: (r) => `${r.consistency.met}${r.consistency.partial ? `+${r.consistency.partial}~` : ""}/${r.consistency.met + r.consistency.partial + r.consistency.missed}`, num: true },
              { label: "On average", value: (r) => r.margin_words ?? "" },
              { label: "Streak", value: (r) => `${r.streak} (best ${r.best_streak})`, num: true },
            ]}
          />
        }
      >
        <ul className="mom-ranked">
          {[...rows].sort((a, b) => (b.consistency.pct ?? -1) - (a.consistency.pct ?? -1)).map((r) => (
            <HabitLine key={r.habit.id} r={r} onOpen={() => shell.go("habit", r.habit.id)} />
          ))}
        </ul>
      </ChartCard>
    </div>
  );
}

function HabitLine({ r, onOpen }: { r: ProgressRow; onOpen: () => void }) {
  const color = slot(r.habit.color);
  const pct = r.consistency.pct;
  return (
    <li className="mom-ranked-row">
      <button className="mom-link-plain mom-ranked-name" onClick={onOpen}>
        <span className="mom-dot" style={{ background: color }} />
        {r.habit.name}
      </button>
      <div className="mom-ranked-bar" aria-hidden>
        <div style={{ width: `${pct ?? 0}%`, background: color }} />
      </div>
      <span className="mom-ranked-pct num">{pct == null ? "–" : `${Math.round(pct)}%`}</span>
      <Sparkline values={r.trend.slice(-24).map((t) => t.pct)} label={`${r.habit.name} consistency trend`} />
      <StateDots recent={r.recent} color={color} />
      <span className="mom-muted mom-small mom-nowrap">{r.streak ? `${r.streak}-${r.streak_unit} streak` : "no streak"}</span>
    </li>
  );
}
