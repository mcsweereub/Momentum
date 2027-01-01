import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { ACCENT, ChartCard, ColumnChart, DataTable, MUTED, slot } from "../charts";
import { addDays, dayWords, fmtNumber, longDate, shortDate } from "../format";
import type { FoodDay, FoodField, Meal } from "../types";
import { ErrorNote, PageHead, SourceBadge } from "../ui";

const FIELDS: { field: FoodField; label: string; unit: string }[] = [
  { field: "kcal", label: "Calories", unit: "kcal" },
  { field: "protein", label: "Protein", unit: "g" },
  { field: "carbs", label: "Carbs", unit: "g" },
  { field: "fat", label: "Fat", unit: "g" },
  { field: "fibre", label: "Fibre", unit: "g" },
];
const MEALS: Meal[] = ["breakfast", "lunch", "dinner", "snack", ""];
const MEAL_WORDS: Record<Meal, string> = { breakfast: "Breakfast", lunch: "Lunch", dinner: "Dinner", snack: "Snacks", "": "Other" };

const num = (s: string) => (s.trim() === "" ? undefined : Number(s.replace(",", ".")));

/** Calories and macros: today against your targets, what you ate, and the last month. */
export function FoodView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [day, setDay] = useState("");
  const on = day || shell.today;
  const { data, error, loading } = useLoad(() => api.food(on), [on, shell.version]);
  const [err, setErr] = useState<string | null>(null);

  return (
    <div className={loading && data ? "is-loading" : ""}>
      <PageHead title="Food" sub={`${dayWords(on, shell.today)}: calories and macros.`}>
        <div className="mom-daynav">
          <button onClick={() => setDay(addDays(on, -1))} aria-label="Previous day">
            ‹
          </button>
          <input type="date" value={on} max={shell.today} onChange={(e) => e.target.value && setDay(e.target.value)} aria-label="Day" />
          <button onClick={() => setDay(addDays(on, 1))} disabled={on === shell.today} aria-label="Next day">
            ›
          </button>
        </div>
      </PageHead>
      <ErrorNote error={error ?? err} />
      {data && <Totals data={data} />}
      {data && <EatForm shell={shell} day={on} data={data} />}
      {data && data.items.length > 0 && (
        <section className="mom-card">
          <h2>Eaten</h2>
          {MEALS.filter((m) => data.items.some((i) => i.meal === m)).map((m) => (
            <div key={m}>
              <h4>{MEAL_WORDS[m]}</h4>
              <ul className="mom-plain-list">
                {data.items
                  .filter((i) => i.meal === m)
                  .map((i) => (
                    <li key={i.id} className="mom-row mom-log-line">
                      <span>
                        {i.name}
                        {i.servings !== 1 && ` × ${fmtNumber(i.servings)}`}
                      </span>
                      <span className="mom-muted mom-small">
                        {i.estimated ? "about " : ""}
                        {FIELDS.filter((f) => i[f.field] != null)
                          .map((f) => `${fmtNumber(i[f.field]!)} ${f.unit}${f.field === "kcal" ? "" : ` ${f.label.toLowerCase()}`}`)
                          .join(" · ")}
                      </span>
                      <SourceBadge source={i.source} />
                      <button className="mom-quiet mom-small mom-push" aria-label={`Delete ${i.name}`} onClick={() => api.deleteEaten(i.id).then(shell.changed, (e) => setErr(e.message))}>
                        ✕
                      </button>
                    </li>
                  ))}
              </ul>
            </div>
          ))}
        </section>
      )}
      <Trend version={shell.version} today={shell.today} targets={data?.targets} />
      {data && <Targets shell={shell} data={data} />}
      {data && data.foods.length > 0 && (
        <details className="mom-card mom-more">
          <summary>Saved foods ({data.foods.length})</summary>
          <ul className="mom-plain-list">
            {data.foods.map((f) => (
              <li key={f.id} className="mom-row mom-log-line">
                <span>
                  {f.name}
                  {f.serving && <span className="mom-muted"> ({f.serving})</span>}
                </span>
                <span className="mom-muted mom-small">{fmtNumber(f.kcal)} kcal{f.protein != null && ` · ${fmtNumber(f.protein)} g protein`}</span>
                <button className="mom-quiet mom-small mom-push" aria-label={`Forget ${f.name}`} onClick={() => api.forgetFood(f.id).then(shell.changed, (e) => setErr(e.message))}>
                  ✕
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function Totals({ data }: { data: FoodDay }) {
  return (
    <div className="mom-kpis mom-kpis-4">
      {FIELDS.filter((f) => f.field !== "fibre" || data.totals.fibre != null || data.targets.fibre).map((f) => {
        const total = data.totals[f.field];
        const card = data.targets[f.field];
        const target = card?.habit.target;
        const over = card?.habit.goal === "at_most" && target != null && (total ?? 0) > target;
        const missing = data.totals.missing[f.field];
        return (
          <div key={f.field} className="mom-card mom-stat">
            <div className="mom-stat-label">{f.label}</div>
            <div className="mom-stat-value">
              {total == null ? "–" : fmtNumber(total)} <span className="mom-muted mom-small">{f.unit}</span>
            </div>
            {target != null && (
              <>
                <div className={`mom-meter ${over ? "over" : ""}`} aria-hidden>
                  <div style={{ width: `${Math.min(100, (100 * (total ?? 0)) / (target || 1))}%`, background: over ? undefined : slot(card!.habit.color) }} />
                </div>
                <div className={`mom-stat-note ${over ? "mom-danger-text" : ""}`}>
                  {card!.habit.goal === "at_most" ? "at most" : "at least"} {fmtNumber(target)} {f.unit}
                  {total != null && ` · ${fmtNumber(Math.abs(target - total))} ${total > target ? "over" : "to go"}`}
                </div>
              </>
            )}
            {missing != null && <div className="mom-stat-note">{missing} item(s) without it</div>}
          </div>
        );
      })}
    </div>
  );
}

function EatForm({ shell, day, data }: { shell: Shell; day: string; data: FoodDay }) {
  const api = useApi();
  const blank = { name: "", servings: "1", kcal: "", protein: "", carbs: "", fat: "", fibre: "" };
  const [v, setV] = useState(blank);
  const [meal, setMeal] = useState<Meal>("");
  const [save, setSave] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const saved = data.foods.find((f) => f.name.toLowerCase() === v.name.trim().toLowerCase());
  const own = FIELDS.some((f) => v[f.field].trim() !== "");
  const set = (k: keyof typeof blank) => (e: { target: { value: string } }) => setV((o) => ({ ...o, [k]: e.target.value }));
  const valid = !!v.name.trim() && (num(v.servings) ?? 0) > 0 && (own || !!saved) && FIELDS.every((f) => v[f.field].trim() === "" || Number.isFinite(num(v[f.field])));

  const submit = () => {
    setBusy(true);
    setError(null);
    const item = { name: v.name.trim(), servings: num(v.servings), ...Object.fromEntries(FIELDS.map((f) => [f.field, num(v[f.field])])) };
    api
      .eat([item], { date: day, meal, save: save && own })
      .then(() => {
        setV(blank);
        setSave(false);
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
          if (valid) submit();
        }}
      >
        <div className="mom-form-grid">
          <label className="mom-span-2">
            Food
            <input list="mom-foods" value={v.name} onChange={set("name")} maxLength={80} placeholder="Chicken wrap, or a saved food" />
            <datalist id="mom-foods">
              {data.foods.map((f) => (
                <option key={f.id} value={f.name} />
              ))}
            </datalist>
          </label>
          <label>
            Servings
            <input value={v.servings} onChange={set("servings")} inputMode="decimal" />
          </label>
          <label>
            Meal
            <select value={meal} onChange={(e) => setMeal(e.target.value as Meal)}>
              {MEALS.map((m) => (
                <option key={m} value={m}>
                  {m ? MEAL_WORDS[m] : "–"}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="mom-macro-inputs">
          {FIELDS.map((f) => (
            <label key={f.field}>
              {f.label} ({f.unit})
              <input value={v[f.field]} onChange={set(f.field)} inputMode="decimal" placeholder={saved ? String(saved[f.field] ?? "") : ""} />
            </label>
          ))}
        </div>
        <p className="mom-muted mom-small">
          Numbers are per serving. Leave them blank for a saved food. Or tell Claude what you ate and it will fill them in, marked as an estimate.
        </p>
        <ErrorNote error={error} />
        <div className="mom-row">
          <button type="submit" className="mom-primary" disabled={busy || !valid}>
            Add
          </button>
          {own && (
            <label className="mom-check">
              <input type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} />
              Save for next time
            </label>
          )}
        </div>
      </form>
    </section>
  );
}

function Trend({ version, today, targets }: { version: number; today: string; targets?: FoodDay["targets"] }) {
  const api = useApi();
  const [field, setField] = useState<FoodField>("kcal");
  const { data } = useLoad(() => api.foodTrend(addDays(today, -29)), [today, version]);
  if (!data || !data.days.some((d) => d.items)) return null;
  const f = FIELDS.find((x) => x.field === field)!;
  const target = targets?.[field]?.habit.target;
  const average = data.average[field];
  return (
    <ChartCard
      title={`${f.label} by day`}
      caption={`${average == null ? "" : `Average ${fmtNumber(average)} ${f.unit} over ${data.logged_days} logged day(s) before today. `}A gap means nothing was logged.`}
      actions={
        <select value={field} onChange={(e) => setField(e.target.value as FoodField)} aria-label="Measure">
          {FIELDS.map((x) => (
            <option key={x.field} value={x.field}>
              {x.label}
            </option>
          ))}
        </select>
      }
      table={
        <DataTable
          rows={[...data.days].reverse().filter((d) => d.items)}
          columns={[
            { label: "Day", value: (d) => longDate(d.date) },
            ...FIELDS.map((x) => ({ label: `${x.label} (${x.unit})`, value: (d: (typeof data.days)[number]) => (d[x.field] == null ? "–" : fmtNumber(d[x.field]!)), num: true })),
          ]}
        />
      }
    >
      <ColumnChart
        labels={data.days.map((d) => shortDate(d.date))}
        details={data.days.map((d) => `${longDate(d.date)}${d.items ? "" : " · nothing logged"}`)}
        series={[{ id: "v", label: f.label, color: ACCENT, values: data.days.map((d) => d[field] ?? 0) }]}
        refs={target != null ? [{ value: target, label: `target ${fmtNumber(target)}`, color: MUTED }] : []}
        format={(x) => `${fmtNumber(x)} ${f.unit}`}
        label={`${f.label} each day for the last 30 days`}
        height={220}
        totalLabel={false}
      />
    </ChartCard>
  );
}

function Targets({ shell, data }: { shell: Shell; data: FoodDay }) {
  const api = useApi();
  const [v, setV] = useState<Partial<Record<FoodField, string>>>({});
  const [error, setError] = useState<string | null>(null);
  const changed = FIELDS.filter((f) => (num(v[f.field] ?? "") ?? 0) > 0);
  const none = Object.keys(data.targets).length === 0;
  return (
    <details className="mom-card mom-more" open={none}>
      <summary>{none ? "Set your daily targets" : "Change targets"}</summary>
      <p className="mom-muted mom-small mom-mt">
        Each target is an ordinary habit (so it gets streaks, history and a place on Today) that fills itself from this log. Calories, carbs and fat are
        "at most"; protein and fibre "at least". Change the direction or add a looser threshold on the Habits page.
      </p>
      <form
        className="mom-form"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          api.setTargets(Object.fromEntries(changed.map((f) => [f.field, num(v[f.field]!)!]))).then(() => {
            setV({});
            shell.changed();
          }, (x) => setError(x.message));
        }}
      >
        <div className="mom-macro-inputs">
          {FIELDS.map((f) => (
            <label key={f.field}>
              {f.label} ({f.unit})
              <input value={v[f.field] ?? ""} onChange={(e) => setV((o) => ({ ...o, [f.field]: e.target.value }))} inputMode="decimal" placeholder={String(data.targets[f.field]?.habit.target ?? "")} />
            </label>
          ))}
        </div>
        <ErrorNote error={error} />
        <div className="mom-row">
          <button type="submit" className="mom-primary" disabled={!changed.length}>
            Save targets
          </button>
        </div>
      </form>
    </details>
  );
}
