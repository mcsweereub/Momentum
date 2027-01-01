import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { ACCENT, ChartCard, ColumnChart, DataTable, LineChart, StatTile } from "../charts";
import { fmtNumber, fmtTime, longDate, plural } from "../format";
import type { ExerciseHistory, TrainingData } from "../types";
import { ErrorNote, PageHead, RangePicker, rangeFrom, type RangeKey } from "../ui";

/** Workouts: log sets and cardio, weekly totals, one exercise's progress, and what you did each day. */
export function TrainingView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [range, setRange] = useState<RangeKey>("90d");
  const [picked, setPicked] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const from = rangeFrom(range, shell.today);
  const { data, error: loadError, loading } = useLoad(() => api.training(from), [from, shell.version]);
  const used = data?.exercises.filter((e) => e.sessions > 0) ?? [];
  const current = used.find((e) => e.id === picked) ?? [...used].sort((a, b) => b.sessions - a.sessions)[0];

  const totals = (data?.weeks ?? []).reduce(
    (t, w) => ({ days: t.days + w.days, sets: t.sets + w.sets, volume: t.volume + w.volume, km: t.km + w.cardio_km, min: t.min + w.cardio_min }),
    { days: 0, sets: 0, volume: 0, km: 0, min: 0 },
  );

  return (
    <div className={loading && data ? "is-loading" : ""}>
      <PageHead title="Training" sub="Weights and cardio: what you did, and whether it's going up.">
        <RangePicker value={range} onChange={setRange} />
      </PageHead>
      <ErrorNote error={loadError ?? error} />
      <WorkoutForm shell={shell} data={data} />
      {data && used.length === 0 && (
        <p className="mom-muted">Nothing logged yet. Add a set above, or tell Claude: "bench 60 kilos, three sets of 8, then a 5k in 28 minutes".</p>
      )}
      {data && used.length > 0 && (
        <>
          <div className="mom-kpis mom-kpis-4">
            <StatTile label="Training days" value={totals.days} note="in this period" />
            <StatTile label="Sets" value={totals.sets.toLocaleString("en-GB")} note="strength sets" />
            <StatTile label="Weight lifted" value={`${fmtNumber(Math.round(totals.volume))} kg`} note="reps × weight, added up" />
            <StatTile label="Cardio" value={`${fmtNumber(totals.km)} km`} note={`${fmtTime(totals.min)} in total`} />
          </div>
          <div className="mom-grid-2">
            <WeekChart data={data} title="Weight lifted each week" unit="kg" pick={(w) => w.volume} />
            <WeekChart data={data} title="Cardio distance each week" unit="km" pick={(w) => w.cardio_km} />
          </div>
          {current && (
            <>
              <div className="mom-filters">
                <label className="mom-inline">
                  Exercise
                  <select value={current.id} onChange={(e) => setPicked(Number(e.target.value))}>
                    {used.map((e) => (
                      <option key={e.id} value={e.id}>
                        {e.name}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <ExercisePanel id={current.id} version={shell.version} />
            </>
          )}
          <section className="mom-card">
            <h2>Workouts</h2>
            <ul className="mom-plain-list">
              {data.days.slice(0, 30).map((d) => (
                <li key={d.date} className="mom-log-day">
                  <strong>{longDate(d.date)}</strong>
                  {d.exercises.map((x) => (
                    <div key={x.exercise_id} className="mom-row mom-log-line">
                      <button className="mom-link" onClick={() => setPicked(x.exercise_id)}>
                        {x.exercise}
                      </button>
                      <span>{x.words}</span>
                      <button
                        className="mom-quiet mom-small mom-push"
                        title="Delete the last set of this exercise on this day"
                        aria-label={`Delete the last ${x.exercise} set on ${longDate(d.date)}`}
                        onClick={() => api.deleteSet(x.rows[x.rows.length - 1].id).then(shell.changed, (e) => setError(e.message))}
                      >
                        ✕ last {x.kind === "cardio" ? "effort" : "set"}
                      </button>
                    </div>
                  ))}
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  );
}

function WorkoutForm({ shell, data }: { shell: Shell; data?: TrainingData }) {
  const api = useApi();
  const [date, setDate] = useState("");
  const [name, setName] = useState("");
  const [sets, setSets] = useState("");
  const [kind, setKind] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const names = [...(data?.exercises.map((e) => e.name) ?? []), ...(data?.catalogue ?? [])];
  const isNew = !!name.trim() && !!data && !names.some((n) => n.toLowerCase() === name.trim().toLowerCase());

  const submit = () => {
    setBusy(true);
    setError(null);
    api
      .logWorkout([{ exercise: name.trim(), sets: sets.trim() }], { date: date || shell.today, new: kind === "new" })
      .then((r) => {
        setDone(r.logged.flatMap((x) => [`${x.exercise}: ${x.words}`, ...x.records.map((p) => `New personal best, ${p}`)]));
        setSets("");
        setKind("");
        shell.changed();
      }, (e) => setError(e.message))
      .finally(() => setBusy(false));
  };

  return (
    <section className="mom-card">
      <form
        className="mom-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim() && sets.trim()) submit();
        }}
      >
        <div className="mom-form-grid">
          <label>
            Exercise
            <input list="mom-exercises" value={name} onChange={(e) => setName(e.target.value)} maxLength={60} placeholder="Bench press, Run…" />
            <datalist id="mom-exercises">
              {names.map((n) => (
                <option key={n} value={n} />
              ))}
            </datalist>
          </label>
          <label className="mom-span-2">
            Sets, or distance and time
            <input value={sets} onChange={(e) => setSets(e.target.value)} maxLength={400} placeholder="60x8 60x8 62.5x6  ·  5km 27:30 150bpm" />
          </label>
          <label>
            Day
            <input type="date" value={date || shell.today} max={shell.today} onChange={(e) => setDate(e.target.value)} />
          </label>
        </div>
        <p className="mom-muted mom-small">
          Weights are kg × reps (60x8), or kg × reps × sets (100x5x3). Reps alone (10 8 7) means bodyweight. Cardio takes km, minutes:seconds and heart rate.
        </p>
        {isNew && (
          <label className="mom-check">
            <input type="checkbox" checked={kind === "new"} onChange={(e) => setKind(e.target.checked ? "new" : "")} />
            Add "{name.trim()}" as a new exercise (needed unless it's another name for a known one)
          </label>
        )}
        <ErrorNote error={error} />
        <div className="mom-row">
          <button type="submit" className="mom-primary" disabled={busy || !name.trim() || !sets.trim()}>
            Log
          </button>
        </div>
      </form>
      {done.map((d) => (
        <p key={d} className="mom-muted mom-small">
          {d.startsWith("New") ? "★ " : "Logged "}
          {d}
        </p>
      ))}
    </section>
  );
}

function WeekChart({ data, title, unit, pick }: { data: TrainingData; title: string; unit: string; pick: (w: TrainingData["weeks"][number]) => number }) {
  const weeks = data.weeks;
  return (
    <ChartCard
      title={title}
      table={
        <DataTable
          rows={[...weeks].reverse()}
          columns={[
            { label: "Week of", value: (w) => longDate(w.start) },
            { label: unit, value: (w) => fmtNumber(pick(w)), num: true },
            { label: "Training days", value: (w) => w.days, num: true },
          ]}
        />
      }
    >
      <ColumnChart
        labels={weeks.map((w) => w.label)}
        details={weeks.map((w) => `Week of ${longDate(w.start)} · ${plural(w.days, "training day")}`)}
        series={[{ id: "v", label: unit, color: ACCENT, values: weeks.map(pick) }]}
        format={(v) => `${fmtNumber(v)} ${unit}`}
        label={title}
        height={220}
      />
    </ChartCard>
  );
}

function ExercisePanel({ id, version }: { id: number; version: number }) {
  const api = useApi();
  const { data, error } = useLoad(() => api.exercise(id), [id, version]);
  if (!data) return <ErrorNote error={error} />;
  const cardio = data.exercise.kind === "cardio";
  const b = data.bests;
  const bestWords = cardio
    ? [b.distance != null && `longest ${fmtNumber(b.distance)} km`, b.pace != null && `fastest ${fmtTime(b.pace)}/km`, b.minutes != null && `longest time ${fmtTime(b.minutes)}`]
    : [b.weight != null && `heaviest ${fmtNumber(b.weight)} kg`, b.e1rm != null && `estimated one-rep max ${fmtNumber(b.e1rm)} kg`, b.reps != null && `most bodyweight reps ${b.reps}`];
  const chart = chartFor(data);
  return (
    <ChartCard
      title={`${data.exercise.name}: ${chart.title}`}
      caption={`Best so far: ${bestWords.filter(Boolean).join(", ") || "–"}.${!cardio && b.e1rm != null ? " The one-rep max is an estimate from sets of 10 reps or fewer." : ""}`}
      table={
        <DataTable
          rows={[...data.days].reverse()}
          columns={[
            { label: "Day", value: (d) => longDate(d.date) },
            { label: cardio ? "Efforts" : "Sets", value: (d) => d.words },
            cardio
              ? { label: "Pace /km", value: (d) => (d.pace ? fmtTime(d.pace) : "–"), num: true }
              : { label: "Lifted (kg)", value: (d) => fmtNumber(d.volume ?? 0), num: true },
          ]}
        />
      }
    >
      <LineChart
        labels={data.days.map((d) => longDate(d.date).replace(/^\w+,? /, "").replace(/ \d{4}$/, ""))}
        details={data.days.map((d) => `${longDate(d.date)} · ${d.words}`)}
        series={[{ id: "x", label: chart.title, color: ACCENT, values: data.days.map(chart.pick) }]}
        format={chart.format}
        label={`${data.exercise.name}: ${chart.title}`}
        zeroBased={false}
        height={240}
      />
    </ChartCard>
  );
}

/** The one line that best shows progress for this exercise, from what's actually been logged. */
function chartFor(h: ExerciseHistory): { title: string; pick: (d: ExerciseHistory["days"][number]) => number | null; format: (v: number) => string } {
  if (h.exercise.kind === "cardio") {
    if (h.days.some((d) => d.pace)) return { title: "pace per km (lower is faster)", pick: (d) => d.pace ?? null, format: fmtTime };
    if (h.days.some((d) => d.distance)) return { title: "distance", pick: (d) => d.distance ?? null, format: (v) => `${fmtNumber(v)} km` };
    return { title: "time", pick: (d) => d.minutes ?? null, format: fmtTime };
  }
  if (h.days.some((d) => d.e1rm)) return { title: "estimated one-rep max", pick: (d) => d.e1rm ?? null, format: (v) => `${fmtNumber(v)} kg` };
  if (h.days.some((d) => d.weight)) return { title: "heaviest weight", pick: (d) => d.weight ?? null, format: (v) => `${fmtNumber(v)} kg` };
  return { title: "total reps", pick: (d) => d.reps ?? null, format: (v) => `${fmtNumber(v)} reps` };
}
