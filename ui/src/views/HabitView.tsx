import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { ChartCard, ColumnChart, DataTable, FG, Heatmap, LineChart, MUTED, StatTile, compact, slot, tint, type HeatDay } from "../charts";
import { addDays, fmtValue, longDate, marginWords, parseIso, plural, shortDate, unitOf } from "../format";
import type { Habit, HabitStats, State } from "../types";

/** Habits graded by how well, not just met or missed: times of day and those with a "partly met" threshold. */
const graded = (h: Habit) => h.goal !== "none" && h.target != null && (h.kind === "time" || h.partial != null || h.goal === "between");
const isAvoid = (h: Habit) => h.kind === "check" && h.goal === "at_most" && h.period === "day" && !h.target;
/** The fitted trend line's value at each date (null outside the fitted window). */
function trendValues(data: HabitStats, dates: string[]): (number | null)[] {
  const t = data.trend;
  if (!t) return dates.map(() => null);
  const a = parseIso(t.from).getTime();
  const b = parseIso(t.to).getTime();
  return dates.map((d) => {
    const x = parseIso(d).getTime();
    if (x < a || x > b) return null;
    return t.start_value + ((t.end_value - t.start_value) * (x - a)) / (b - a || 1);
  });
}
/** The value on the chart axis: times wrap around the target (00:45 plots after 23:40). */
const axisValue = (h: Habit, d: { value: number | null; x?: number | null }) => (h.kind === "time" ? (d.x ?? null) : d.value);
/** Columns: the habit colour when met, lighter when partly met, grey otherwise. */
const stateFill = (h: Habit, st: State | null, color: string) => (st === "met" || h.goal === "none" ? color : st === "partial" ? tint(color) : MUTED);
import { ErrorNote, PageHead, RangePicker, SourceBadge, rangeFrom, stateWord, type RangeKey } from "../ui";
import { HabitForm } from "./HabitsView";
import type { Derive } from "../types";

const deriveWords = (d: Derive) =>
  d.type === "sleep" ? "worked out from bedtime and wake-up" : d.type === "food" ? "filled from the food log" : "filled from the workout log";

export function HabitView({ shell, habitId }: { shell: Shell; habitId: number }) {
  const api = useApi();
  const [range, setRange] = useState<RangeKey>("90d");
  const [editing, setEditing] = useState(false);
  const from = rangeFrom(range, shell.today);
  const { data, error, loading } = useLoad(() => api.stats(habitId, from), [habitId, from, shell.version]);
  if (!data) return <ErrorNote error={error} />;
  const h = data.habit;
  const color = slot(h.color);
  const s = data.stats;
  const daily = h.period === "day";
  const summed = h.kind === "check" || h.aggregate === "sum";
  const cons = data.consistency;
  const latest = [...data.days].reverse().find((d) => d.value != null);
  // the calendar shows met/missed (or simply "logged") unless the amount itself is the point
  const heatByValue = summed && h.kind !== "check" && (h.goal === "none" || !daily);

  return (
    <div className={loading ? "is-loading" : ""}>
      <PageHead
        title={
          <>
            <span className="mom-dot mom-dot-lg" style={{ background: color }} />
            {h.name}
          </>
        }
        sub={`${data.target_words} · ${data.current.progress_words}${h.category ? ` · ${h.category}` : ""}${h.caveat ? ` · caveat: ${h.caveat}` : ""}${h.derive ? ` · ${deriveWords(h.derive)}` : ""}`}
      >
        <RangePicker value={range} onChange={setRange} />
        <button onClick={() => setEditing((e) => !e)}>{editing ? "Close" : "Edit"}</button>
      </PageHead>
      <ErrorNote error={error} />
      {editing && (
        <div className="mom-card">
          <HabitForm
            initial={h}
            onSaved={() => {
              setEditing(false);
              shell.changed();
            }}
            onCancel={() => setEditing(false)}
            onDeleted={() => {
              shell.changed();
              shell.go("habits");
            }}
          />
        </div>
      )}
      <div className="mom-kpis mom-kpis-4">
        {data.since_slip != null ? (
          <StatTile label="Clean for" value={plural(data.since_slip, "day")} note={`best clean run: ${plural(data.streak.best, "day")}`} />
        ) : (
          <StatTile label="Current streak" value={plural(data.streak.current, data.streak.unit)} note={`best: ${plural(data.streak.best, data.streak.unit)}`} />
        )}
        <StatTile
          label={h.goal === "none" ? "Logged" : isAvoid(h) ? "Clean days" : "Target met"}
          value={cons.pct == null ? "–" : `${Math.round(cons.pct)}%`}
          note={
            cons.met + cons.partial + cons.missed
              ? `${cons.met}${cons.partial ? ` (+${cons.partial} partly)` : ""} of ${plural(cons.met + cons.partial + cons.missed, data.streak.unit)}${cons.partial ? ", partly counts half" : " in this period"}`
              : "no finished periods yet"
          }
        />
        <StatTile
          label={summed && h.kind !== "check" ? "Average a day" : isAvoid(h) ? "Slips" : h.kind === "check" ? "Days done" : "Average"}
          value={h.kind === "check" ? String(s.logged_days) : fmtValue(h, s.per_day)}
          note={h.kind === "check" ? `of ${plural(s.days, "day")}` : summed && s.total != null ? `${fmtValue(h, s.total)} in total` : `${plural(s.logged_days, "day")} logged`}
        />
        {data.trend ? (
          <StatTile
            label="Trend (8 weeks)"
            value={`${data.trend.per_week < 0 ? "−" : "+"}${fmtValue(h, Math.abs(data.trend.per_week))} / week`}
            note={data.trend.words.split("; ")[1] ?? `latest ${latest ? fmtValue(h, latest.value) : "–"}`}
          />
        ) : graded(h) && h.goal !== "between" ? (
          <StatTile label="On average" value={s.margin_words || "–"} note={s.margin_words ? `against ${h.kind === "time" ? "the" : "your"} target, finished ${data.streak.unit}s` : "no finished periods yet"} />
        ) : summed || h.kind === "check" ? (
          <StatTile
            label={h.kind === "check" ? "Entries" : "Best day"}
            value={h.kind === "check" ? String(s.entries) : s.best_day ? fmtValue(h, s.best_day.value) : "–"}
            note={h.kind === "check" ? `since ${longDate(data.started)}` : s.best_day ? longDate(s.best_day.date) : undefined}
          />
        ) : (
          <StatTile label="Latest" value={latest ? fmtValue(h, latest.value) : "–"} note={latest ? longDate(latest.date) : "nothing logged in this period"} />
        )}
      </div>
      <div className="mom-grid-2">
        <ValueChart data={data} shell={shell} />
        <ConsistencyChart data={data} />
      </div>
      <ChartCard
        title="Calendar"
        caption={
          isAvoid(h)
            ? "Each square is a day: filled when clean, outlined on a slip."
            : !heatByValue && daily && h.goal !== "none"
            ? `Each square is a day: filled when the target was met${h.partial != null ? ", lighter when partly met" : ""}, outlined when it was missed, a dot on days off.`
            : heatByValue
              ? `Each square is a day; darker = more${h.unit ? ` ${h.unit}` : ""}.`
              : "Each square is a day: filled on days you logged it."
        }
        table={
          <DataTable
            rows={[...data.days].reverse().filter((d) => d.value != null || (d.state && d.state !== "before"))}
            columns={[
              { label: "Day", value: (d) => longDate(d.date) },
              { label: "Value", value: (d) => fmtValue(h, d.value), num: true },
              { label: "Status", value: (d) => stateWord(d.state) },
              ...(graded(h) ? [{ label: "How well", value: (d: HabitStats["days"][number]) => marginWords(h, d.margin) }] : []),
            ]}
          />
        }
      >
        <Heatmap
          days={data.days.map<HeatDay>((d) => ({ date: d.date, value: d.value, state: daily ? d.state : null }))}
          mode={heatByValue ? "value" : "state"}
          logged={!heatByValue && !(daily && h.goal !== "none")}
          color={color}
          weekStart={shell.weekStart}
          label={`${h.name} by day`}
          format={(d) => `${fmtValue(h, d.value)}${d.state ? ` · ${stateWord(d.state as never)}` : ""}`}
        />
      </ChartCard>
      <EntryList shell={shell} habitId={h.id} />
    </div>
  );
}

/** Values against the target, in the form that fits the habit:
 *  - totals (water, km, minutes): a column per day (per week for long ranges), target as a line,
 *    columns that met it in the habit's colour and the rest grey;
 *  - measures (weight, mood, steps kept as the day's highest): the day's value as a line with a
 *    7-day average, target as a line;
 *  - done / not done: days done per week. */
function ValueChart({ data, shell }: { data: HabitStats; shell: Shell }) {
  const h = data.habit;
  const color = slot(h.color);
  const unit = unitOf(h.kind);
  const fmt = (v: number) => (h.kind === "check" ? plural(Math.round(v), "day") : fmtValue(h, v));
  const ref =
    h.target != null && h.goal !== "none" && h.kind !== "check"
      ? [
          { value: h.target, label: `${h.goal === "between" ? "low" : h.kind === "time" ? (h.goal === "at_most" ? "by" : "from") : h.goal === "at_most" ? "limit" : "target"} ${compact(h.target, unit)}`, color: FG },
          ...(h.goal === "between" && data.hi_x != null && h.target_hi != null ? [{ value: data.hi_x, label: `high ${compact(h.target_hi, unit)}`, color: FG }] : []),
          ...(h.partial != null && data.partial_x != null ? [{ value: data.partial_x, label: `${h.partial_label || "partly"} ${compact(h.partial, unit)}`, color: MUTED }] : []),
        ]
      : [];
  const summed = h.kind === "check" || h.aggregate === "sum";

  if (h.period !== "day") {
    const ps = data.periods;
    const checkRef = h.kind === "check" && h.target ? [{ value: h.target, label: `target ${h.target}`, color: FG }] : ref;
    if (!summed) {
      // a measure (weight): its level per period, on an axis fitted to the values, not from zero
      return (
        <ChartCard title={`${h.period === "week" ? "Weekly" : "Monthly"} ${h.aggregate === "avg" ? "average" : h.aggregate === "max" ? "highest" : "latest"}`} caption={`The ${h.aggregate === "avg" ? "average" : h.aggregate === "max" ? "highest value" : "last value logged"} each ${h.period}; gaps are ${h.period}s with nothing logged.`} table={<PeriodTable data={data} />}>
          <LineChart
            labels={ps.map((p) => p.label)}
            details={ps.map((p) => `${h.period === "week" ? "Week of " : ""}${longDate(p.start)}`)}
            series={[
              { id: "v", label: h.name, color, values: ps.map((p) => axisValue(h, p)) },
              ...(data.trend ? [{ id: "trend", label: "Trend", color: MUTED, values: trendValues(data, ps.map((p) => p.start)), emphasis: "context" as const }] : []),
            ]}
            refs={ref}
            unit={unit}
            format={fmt}
            label={`${h.name} per ${h.period}`}
            zeroBased={h.kind === "scale"}
          />
        </ChartCard>
      );
    }
    return (
      <ChartCard
        title={`${h.period === "week" ? "Weekly" : "Monthly"} ${h.kind === "check" ? "count" : h.aggregate === "sum" ? "total" : "value"}`}
        caption={`One column per ${h.period}; coloured when the target was met${h.partial != null ? ", lighter when partly met" : ""}, grey when not (the current ${h.period} is lighter).`}
        table={<PeriodTable data={data} />}
      >
        <ColumnChart
          labels={ps.map((p) => p.label)}
          details={ps.map((p) => `${h.period === "week" ? "Week of " : ""}${longDate(p.start)} · ${stateWord(p.state)}`)}
          series={[{ id: "v", label: h.name, color, values: ps.map((p) => p.value ?? 0), colors: ps.map((p) => stateFill(h, p.state, color)) }]}
          dim={ps.map((p, i) => (p.state === "pending" ? i : -1)).filter((i) => i >= 0)}
          refs={checkRef}
          unit={h.kind === "check" ? "number" : unit}
          format={fmt}
          label={`${h.name} per ${h.period}`}
        />
      </ChartCard>
    );
  }

  const days = data.days.filter((d) => d.state !== "before");
  if (h.kind === "check" || days.length > 92) {
    // weekly: days done (check) or the average per day (totals) or the average value (measures)
    const weeks = new Map<string, { n: number; sum: number; due: number }>();
    for (const d of days) {
      const dt = parseIso(d.date);
      const back = (((dt.getDay() + 6) % 7) - shell.weekStart + 7) % 7;
      const wk = addDays(d.date, -back);
      const w = weeks.get(wk) ?? { n: 0, sum: 0, due: 0 };
      if (d.value != null) {
        w.n += 1;
        w.sum += h.kind === "check" ? (d.value > 0 ? 1 : 0) : (axisValue(h, d) ?? 0);
      }
      if (d.state !== "rest") w.due += 1;
      weeks.set(wk, w);
    }
    const rows = [...weeks].map(([wk, w]) => ({
      wk,
      v: h.kind === "check" ? w.sum : summed ? w.sum / Math.max(1, w.due) : w.n ? w.sum / w.n : null,
      due: w.due,
    }));
    const per = isAvoid(h) ? "Slips each week" : h.kind === "check" ? "Days done each week" : summed ? "Average a day, by week" : "Weekly average";
    return (
      <ChartCard
        title={per}
        caption={isAvoid(h) ? "How many days you slipped each week; fewer is better." : h.kind === "check" ? "How many days you did it each week; the line is the days it was due." : "Long ranges are shown by week so the trend reads; the line is the daily target."}
        table={
          <DataTable
            rows={[...rows].reverse()}
            columns={[
              { label: "Week of", value: (r) => longDate(r.wk) },
              { label: h.kind === "check" ? "Days done" : "Value", value: (r) => (r.v == null ? "–" : fmt(r.v)), num: true },
              ...(h.kind === "check" ? [{ label: "Days due", value: (r: (typeof rows)[number]) => r.due, num: true }] : []),
            ]}
          />
        }
      >
        {summed ? (
          <ColumnChart
            labels={rows.map((r) => shortDate(r.wk))}
            details={rows.map((r) => `Week of ${longDate(r.wk)}`)}
            series={[{ id: "v", label: h.name, color, values: rows.map((r) => r.v ?? 0) }]}
            net={h.kind === "check" && !isAvoid(h) ? rows.map((r) => r.due) : undefined}
            netLabel="days due"
            refs={ref}
            unit={h.kind === "check" ? "number" : unit}
            format={fmt}
            label={per}
          />
        ) : (
          <LineChart
            labels={rows.map((r) => shortDate(r.wk))}
            series={[{ id: "v", label: h.name, color, values: rows.map((r) => r.v) }]}
            refs={ref}
            unit={unit}
            format={fmt}
            label={per}
            zeroBased={h.kind !== "amount" && h.kind !== "time"}
          />
        )}
      </ChartCard>
    );
  }

  if (summed) {
    return (
      <ChartCard
        title="Each day"
        caption={h.goal === "none" ? "What you logged each day." : `Coloured on days the target was ${h.goal === "at_most" ? "kept to" : "met"}${h.partial != null ? `, lighter when partly met (${h.partial_label || "the looser threshold"})` : ""}, grey otherwise. The line is the daily ${h.goal === "at_most" ? "limit" : "target"}.`}
        table={<DayTable data={data} />}
      >
        <ColumnChart
          labels={days.map((d) => shortDate(d.date))}
          details={days.map((d) => `${longDate(d.date)}${d.state ? ` · ${stateWord(d.state)}` : ""}`)}
          series={[{ id: "v", label: h.name, color, values: days.map((d) => d.value ?? 0), colors: days.map((d) => stateFill(h, d.state, color)) }]}
          dim={days.map((d, i) => (d.state === "pending" ? i : -1)).filter((i) => i >= 0)}
          refs={ref}
          unit={unit}
          format={fmt}
          label={`${h.name} each day`}
        />
      </ChartCard>
    );
  }

  // measures: the day's value + a 7-day average (of the days that have one)
  const vals = days.map((d) => axisValue(h, d));
  const avg = vals.map((_, i) => {
    const win = vals.slice(Math.max(0, i - 6), i + 1).filter((v): v is number => v != null);
    return win.length ? win.reduce((a, b) => a + b, 0) / win.length : null;
  });
  return (
    <ChartCard
      title="Each day"
      caption={h.kind === "time" ? `The time each day, with the 7-day average${h.target != null && h.goal !== "none" ? "; the lines are the target" + (h.partial != null ? " and the partly-met threshold" : "") : ""}. Later is higher.` : "The day's value, with the average of the last 7 days to show the trend."}
      legend={[
        { label: "7-day average", color, shape: "line" },
        { label: "Day's value", color: MUTED, shape: "line" },
      ]}
      table={<DayTable data={data} />}
    >
      <LineChart
        labels={days.map((d) => shortDate(d.date))}
        details={days.map((d) => longDate(d.date))}
        series={[
          { id: "day", label: "Day", color: MUTED, values: vals, emphasis: "context" },
          { id: "avg", label: "7-day avg", color, values: avg },
          ...(data.trend ? [{ id: "trend", label: "Trend", color: FG, values: trendValues(data, days.map((d) => d.date)), emphasis: "context" as const }] : []),
        ]}
        refs={ref}
        unit={unit}
        format={fmt}
        label={`${h.name} each day`}
        zeroBased={h.kind !== "amount" && h.kind !== "time"}
      />
    </ChartCard>
  );
}

function ConsistencyChart({ data }: { data: HabitStats }) {
  const h = data.habit;
  const ps = data.periods.filter((p) => p.rolling != null);
  const w = data.rolling_window;
  const unitWord = h.period === "day" ? "days" : h.period === "week" ? "weeks" : "months";
  return (
    <ChartCard
      title="Consistency over time"
      caption={`Share of the last ${w} ${unitWord} where the target was ${h.goal === "none" ? "logged" : "met"}, at each point.${h.partial != null ? " Partly met counts half." : ""} Days off and days without data don't count either way.`}
      table={
        <DataTable
          rows={[...ps].reverse()}
          columns={[
            { label: h.period === "day" ? "Day" : h.period === "week" ? "Week of" : "Month", value: (p) => longDate(p.start) },
            { label: `Last ${w} ${unitWord}`, value: (p) => `${Math.round(p.rolling ?? 0)}%`, num: true },
            { label: "This one", value: (p) => stateWord(p.state) },
          ]}
        />
      }
    >
      {ps.length ? (
        <LineChart
          labels={ps.map((p) => p.label)}
          details={ps.map((p) => longDate(p.start))}
          series={[{ id: "c", label: "Consistency", color: slot(h.color), values: ps.map((p) => p.rolling ?? null), area: true }]}
          refs={[{ value: 80, label: "80%", color: MUTED }]}
          unit="percent"
          format={(v) => `${Math.round(v)}%`}
          label={`${h.name}: rolling consistency`}
        />
      ) : (
        <p className="mom-muted">Not enough history yet.</p>
      )}
    </ChartCard>
  );
}

function DayTable({ data }: { data: HabitStats }) {
  const h = data.habit;
  return (
    <DataTable
      rows={[...data.days].reverse().filter((d) => d.state !== "before")}
      columns={[
        { label: "Day", value: (d) => longDate(d.date) },
        { label: "Value", value: (d) => fmtValue(h, d.value), num: true },
        { label: "Status", value: (d) => stateWord(d.state) },
        ...(graded(h) ? [{ label: "How well", value: (d: HabitStats["days"][number]) => marginWords(h, d.margin) }] : []),
      ]}
    />
  );
}

function PeriodTable({ data }: { data: HabitStats }) {
  const h = data.habit;
  return (
    <DataTable
      rows={[...data.periods].reverse()}
      columns={[
        { label: h.period === "week" ? "Week of" : "Month", value: (p) => longDate(p.start) },
        { label: "Value", value: (p) => (h.kind === "check" ? `${p.value ?? 0} days` : fmtValue(h, p.value)), num: true },
        { label: "Status", value: (p) => stateWord(p.state) },
        ...(graded(h) ? [{ label: "How well", value: (p: HabitStats["periods"][number]) => marginWords(h, p.margin) }] : []),
      ]}
    />
  );
}

function EntryList({ shell, habitId }: { shell: Shell; habitId: number }) {
  const api = useApi();
  const [limit, setLimit] = useState(15);
  const { data } = useLoad(() => api.entries({ habit_id: habitId, limit }), [habitId, limit, shell.version]);
  if (!data?.entries.length) return null;
  return (
    <section className="mom-card">
      <h2>Recent entries</h2>
      <table className="mom-table">
        <thead>
          <tr>
            <th>Day</th>
            <th className="num">Value</th>
            <th>By</th>
            <th>Note</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {data.entries.map((e) => (
            <tr key={e.id}>
              <td>{longDate(e.date)}</td>
              <td className="num">{e.kind === "check" ? "done" : fmtValue(e, e.value)}</td>
              <td>
                <SourceBadge source={e.source} />
              </td>
              <td className="mom-muted">{e.note}</td>
              <td className="mom-row-actions">
                <button className="mom-quiet mom-small" onClick={() => api.deleteEntry(e.id).then(shell.changed)} aria-label="Delete entry">
                  ✕
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {data.total > data.entries.length && (
        <button className="mom-link mom-mt" onClick={() => setLimit((l) => l + 50)}>
          Show more ({data.total - data.entries.length} older)
        </button>
      )}
    </section>
  );
}
