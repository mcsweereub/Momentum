import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { fmtMinutes, slot } from "../charts";
import { fmtClock, parseClock, parseDuration } from "../format";
import type { Aggregate, Goal, Habit, HabitInput, Kind, Period, Template } from "../types";
import { ErrorNote, PageHead } from "../ui";

const KINDS: { kind: Kind; label: string; hint: string }[] = [
  { kind: "check", label: "Done / not done", hint: "Floss, journal, gym" },
  { kind: "count", label: "Count", hint: "Glasses of water, coffees, push-ups" },
  { kind: "amount", label: "Amount", hint: "Km run, pages read, kg" },
  { kind: "duration", label: "Duration", hint: "Meditation, sleep, screen time" },
  { kind: "scale", label: "Rating", hint: "Mood, energy, pain (1–10)" },
  { kind: "time", label: "Time of day", hint: "Bedtime, wake-up" },
];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const AGG_WORDS: Record<Aggregate, string> = { sum: "Add them up", last: "Keep the latest", max: "Keep the highest", avg: "Average them" };

export function HabitsView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [showArchived, setShowArchived] = useState(false);
  const [creating, setCreating] = useState<HabitInput | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { data } = useLoad(() => api.habits(true), [shell.version]);
  const { data: tpl } = useLoad(() => api.templates(), []);
  const all = data?.habits ?? [];
  const active = all.filter((c) => !c.habit.archived);
  const archived = all.filter((c) => c.habit.archived);
  const taken = new Set(all.map((c) => c.habit.name.toLowerCase()));

  const move = (i: number, d: number) => {
    const ids = active.map((c) => c.habit.id);
    const j = i + d;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    api.reorder(ids).then(shell.changed, (e) => setError(e.message));
  };

  return (
    <div>
      <PageHead title="Habits" sub="What you track, and what counts as a good day or week.">
        {!creating && (
          <button className="mom-primary" onClick={() => setCreating({ kind: "check", goal: "at_least", period: "day" })}>
            New habit
          </button>
        )}
      </PageHead>
      <ErrorNote error={error} />
      {creating && (
        <section className="mom-card">
          <h2>New habit</h2>
          {tpl && <TemplatePicker templates={tpl.templates.filter((t) => !taken.has(t.name.toLowerCase()))} onPick={(t) => setCreating({ ...t })} />}
          <HabitForm
            key={JSON.stringify(creating)}
            initial={creating}
            onSaved={() => {
              setCreating(null);
              shell.changed();
            }}
            onCancel={() => setCreating(null)}
          />
        </section>
      )}
      {active.length === 0 && !creating && <p className="mom-muted">No habits yet. Start with “New habit”: there are ready-made ones to pick from.</p>}
      <ul className="mom-manage">
        {active.map((c, i) => (
          <li key={c.habit.id} className="mom-card mom-manage-row" style={{ borderLeftColor: slot(c.habit.color) }}>
            {editing === c.habit.id ? (
              <HabitForm
                initial={c.habit}
                onSaved={() => {
                  setEditing(null);
                  shell.changed();
                }}
                onCancel={() => setEditing(null)}
                onDeleted={() => {
                  setEditing(null);
                  shell.changed();
                }}
              />
            ) : (
              <div className="mom-manage-line">
                <div className="mom-manage-order">
                  <button className="mom-quiet mom-small" disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move ${c.habit.name} up`}>
                    ▲
                  </button>
                  <button className="mom-quiet mom-small" disabled={i === active.length - 1} onClick={() => move(i, 1)} aria-label={`Move ${c.habit.name} down`}>
                    ▼
                  </button>
                </div>
                <div className="mom-manage-text">
                  <button className="mom-link-plain mom-habit-name" onClick={() => shell.go("habit", c.habit.id)}>
                    {c.habit.name}
                  </button>
                  <span className="mom-muted mom-small">
                    {KINDS.find((k) => k.kind === c.habit.kind)?.label}
                    {c.habit.unit && c.habit.kind !== "duration" ? ` (${c.habit.unit})` : ""} · {c.target_words}
                    {c.habit.category ? ` · ${c.habit.category}` : ""}
                  </span>
                  {c.habit.aliases.length > 0 && <span className="mom-muted mom-small">Also called: {c.habit.aliases.join(", ")}</span>}
                </div>
                <span className="mom-muted mom-small mom-nowrap">{c.entries_total ?? 0} entries</span>
                <button onClick={() => setEditing(c.habit.id)}>Edit</button>
                <button className="mom-quiet" onClick={() => api.updateHabit(c.habit.id, { archived: true }).then(shell.changed, (e) => setError(e.message))}>
                  Archive
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {archived.length > 0 && (
        <section className="mom-mt">
          <button className="mom-link" onClick={() => setShowArchived((s) => !s)}>
            {showArchived ? "Hide" : "Show"} {archived.length} archived
          </button>
          {showArchived && (
            <ul className="mom-manage mom-mt">
              {archived.map((c) => (
                <li key={c.habit.id} className="mom-card mom-manage-row mom-faded-row">
                  <div className="mom-manage-line">
                    <div className="mom-manage-text">
                      <strong>{c.habit.name}</strong>
                      <span className="mom-muted mom-small">
                        {c.target_words} · {c.entries_total ?? 0} entries kept
                      </span>
                    </div>
                    <button onClick={() => api.updateHabit(c.habit.id, { archived: false }).then(shell.changed, (e) => setError(e.message))}>Restore</button>
                    <DeleteButton name={c.habit.name} onDelete={() => api.deleteHabit(c.habit.id).then(shell.changed, (e) => setError(e.message))} />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

function TemplatePicker({ templates, onPick }: { templates: Template[]; onPick: (t: Template) => void }) {
  const groups = new Map<string, Template[]>();
  for (const t of templates) groups.set(t.category ?? "Other", [...(groups.get(t.category ?? "Other") ?? []), t]);
  return (
    <details className="mom-templates" open>
      <summary>Start from a ready-made habit</summary>
      {[...groups].map(([g, ts]) => (
        <div key={g} className="mom-template-group">
          <span className="mom-muted mom-small">{g}</span>
          <div className="mom-chips">
            {ts.map((t) => (
              <button key={t.key} className="mom-chip" onClick={() => onPick(t)}>
                {t.name}
              </button>
            ))}
          </div>
        </div>
      ))}
    </details>
  );
}

function DeleteButton({ name, onDelete }: { name: string; onDelete: () => void }) {
  const [sure, setSure] = useState(false);
  return sure ? (
    <span className="mom-row">
      <span className="mom-danger-text mom-small">Delete {name} and all its entries?</span>
      <button className="mom-danger-btn" onClick={onDelete}>
        Delete
      </button>
      <button className="mom-quiet" onClick={() => setSure(false)}>
        Keep
      </button>
    </span>
  ) : (
    <button className="mom-quiet" onClick={() => setSure(true)}>
      Delete
    </button>
  );
}

/** Create or edit a habit. `initial` with an id = edit. */
export function HabitForm({ initial, onSaved, onCancel, onDeleted }: { initial: HabitInput & { id?: number }; onSaved: () => void; onCancel: () => void; onDeleted?: () => void }) {
  const api = useApi();
  const editing = initial.id != null;
  const [name, setName] = useState(initial.name ?? "");
  const [kind, setKind] = useState<Kind>(initial.kind ?? "check");
  const [unit, setUnit] = useState(initial.unit ?? "");
  const [goal, setGoal] = useState<Goal>(initial.goal ?? "at_least");
  const [period, setPeriod] = useState<Period>(initial.period ?? "day");
  const [target, setTarget] = useState(() => toText(initial.kind, initial.target));
  const [partial, setPartial] = useState(() => toText(initial.kind, initial.partial));
  const [partialLabel, setPartialLabel] = useState(initial.partial_label ?? "");
  const [days, setDays] = useState(initial.days ?? 127);
  const [aggregate, setAggregate] = useState<Aggregate | "">(initial.aggregate ?? "");
  const [scaleMax, setScaleMax] = useState(initial.scale_max ?? 10);
  const [category, setCategory] = useState(initial.category ?? "");
  const [color, setColor] = useState<number | null>(initial.color ?? null);
  const [aliases, setAliases] = useState((initial.aliases ?? []).join(", "));
  const [description, setDescription] = useState(initial.description ?? "");
  const [targetHi, setTargetHi] = useState(() => toText(initial.kind, initial.target_hi));
  const [caveat, setCaveat] = useState(initial.caveat ?? "");
  const sleep = initial.derive?.type === "sleep" ? initial.derive : null;
  const [deriveBed, setDeriveBed] = useState<number | "">(sleep?.bed ?? "");
  const [deriveWake, setDeriveWake] = useState<number | "">(sleep?.wake ?? "");
  // a link to the food or workout log is kept unless it's switched off here
  const [link, setLink] = useState(initial.derive && initial.derive.type !== "sleep" ? initial.derive : null);
  const { data: others } = useLoad(() => api.habits(), []);
  const timeHabits = (others?.habits ?? []).map((c) => c.habit).filter((x) => x.kind === "time" && x.id !== initial.id);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sureDelete, setSureDelete] = useState(false);

  const checkDaily = kind === "check" && period === "day" && goal === "at_least";
  const avoid = kind === "check" && period === "day" && goal === "at_most";
  const between = goal === "between" && kind !== "check";
  const needsTarget = goal !== "none" && !checkDaily && !avoid;
  const targetValue = avoid ? 0 : !needsTarget ? (checkDaily ? 1 : null) : fromText(kind, target);
  const hiValue = between ? fromText(kind, targetHi) : null;
  const hiOk = !between || (hiValue != null && Number.isFinite(hiValue) && (kind === "time" ? hiValue !== targetValue : hiValue > (targetValue ?? 0)));
  const targetOk = !needsTarget || (targetValue != null && Number.isFinite(targetValue) && targetValue >= 0);
  const partialValue = needsTarget && !between && partial.trim() ? fromText(kind, partial) : null;
  const partialOk = !needsTarget || !partial.trim() || (partialValue != null && Number.isFinite(partialValue) && partialValue >= 0);
  const isTime = kind === "time";

  const save = () => {
    setBusy(true);
    setError(null);
    const body: HabitInput = {
      name: name.trim(),
      kind,
      unit: kind === "count" || kind === "amount" ? unit.trim() : "",
      goal,
      target: goal === "none" ? null : targetValue,
      target_hi: between ? hiValue : null,
      caveat: goal === "none" ? "" : caveat.trim(),
      derive: link ?? (kind === "duration" && deriveBed !== "" && deriveWake !== "" ? { type: "sleep", bed: deriveBed, wake: deriveWake } : null),
      partial: partialValue,
      partial_label: partialValue == null ? "" : partialLabel.trim(),
      period,
      days: period === "day" ? days : 127,
      scale_max: scaleMax,
      category: category.trim(),
      aliases: aliases.split(",").map((a) => a.trim()).filter(Boolean),
      description: description.trim(),
      ...(aggregate ? { aggregate } : {}),
      ...(color != null ? { color } : {}),
    };
    (editing ? api.updateHabit(initial.id!, body) : api.createHabit(body)).then(onSaved, (e) => setError(e.message)).finally(() => setBusy(false));
  };

  const per = { day: "a day", week: "a week", month: "a month" }[period];
  return (
    <form
      className="mom-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim() && targetOk && partialOk && hiOk) save();
      }}
    >
      {link && (
        <div className="mom-row">
          <span className="mom-muted mom-small">
            Fills itself from the {link.type === "food" ? `food log (${link.field})` : "workout log"}.
          </span>
          <button type="button" className="mom-link mom-small" onClick={() => setLink(null)}>
            Stop filling it in
          </button>
        </div>
      )}
      <div className="mom-form-grid">
        <label>
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} required autoFocus={!editing} />
        </label>
        <label>
          Category
          <input value={category} onChange={(e) => setCategory(e.target.value)} maxLength={40} placeholder="Health, Fitness, Mind…" />
        </label>
      </div>
      <fieldset className="mom-fieldset">
        <legend>What you record</legend>
        <div className="mom-options">
          {KINDS.map((k) => (
            <button type="button" key={k.kind} className={`mom-option ${kind === k.kind ? "on" : ""}`} aria-pressed={kind === k.kind} onClick={() => setKind(k.kind)}>
              <strong>{k.label}</strong>
              <span className="mom-muted mom-small">{k.hint}</span>
            </button>
          ))}
        </div>
      </fieldset>
      <div className="mom-form-grid">
        {(kind === "count" || kind === "amount") && (
          <label>
            Unit
            <input value={unit} onChange={(e) => setUnit(e.target.value)} maxLength={20} placeholder={kind === "count" ? "glasses, cups, reps" : "km, pages, kg"} />
          </label>
        )}
        {kind === "scale" && (
          <label>
            Ratings from 1 to
            <input type="number" min={2} max={100} value={scaleMax} onChange={(e) => setScaleMax(Number(e.target.value))} className="mom-num" />
          </label>
        )}
        <label>
          Goal
          <select value={goal} onChange={(e) => setGoal(e.target.value as Goal)}>
            <option value="at_least">{isTime ? "Not before… (at the earliest)" : kind === "check" && period === "day" ? "Do it" : "Do at least…"}</option>
            <option value="at_most">{isTime ? "By… (at the latest)" : kind === "check" && period === "day" ? "Avoid it (log only slips)" : "Keep to at most…"}</option>
            {kind !== "check" && <option value="between">{isTime ? "Between two times" : "Stay between…"}</option>}
            <option value="none">No target, just track it</option>
          </select>
        </label>
        {needsTarget && (
          <label>
            {kind === "check" ? "Times" : isTime ? "Time" : "Target"}
            <span className="mom-inline">
              <input type={isTime ? "time" : "text"} value={target} onChange={(e) => setTarget(e.target.value)} className="mom-num" placeholder={kind === "duration" ? "30m, 1h30" : "8"} aria-invalid={!targetOk} />
              <span className="mom-muted">{kind === "duration" || isTime ? "" : kind === "check" ? "times" : unit}</span>
            </span>
          </label>
        )}
        {between && (
          <label>
            {isTime ? "And" : "Up to"}
            <span className="mom-inline">
              <input type={isTime ? "time" : "text"} value={targetHi} onChange={(e) => setTargetHi(e.target.value)} className="mom-num" placeholder={kind === "duration" ? "9h" : "10"} aria-invalid={!hiOk} />
              <span className="mom-muted">{kind === "duration" || isTime ? "" : unit}</span>
            </span>
          </label>
        )}
        <label>
          {goal === "none" ? "Check in" : "Per"}
          <select value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
            <option value="day">day</option>
            <option value="week">week</option>
            <option value="month">month</option>
          </select>
        </label>
      </div>
      {goal !== "none" && (
        <label className="mom-block">
          Caveat (optional): what doesn't count against it
          <input value={caveat} onChange={(e) => setCaveat(e.target.value)} maxLength={200} placeholder={avoid ? "up to 10 minutes to message a friend is fine" : "e.g. a rest day after a long run is fine"} />
        </label>
      )}
      {needsTarget && kind !== "check" && !between && (
        <div className="mom-form-grid">
          <label>
            Partly met {isTime ? (goal === "at_most" ? "by" : "from") : goal === "at_most" ? "up to" : "from"} (optional)
            <input type={isTime ? "time" : "text"} value={partial} onChange={(e) => setPartial(e.target.value)} className="mom-num" placeholder={isTime ? "" : kind === "duration" ? "20m" : goal === "at_most" ? "2500" : "5"} aria-invalid={!partialOk} />
          </label>
          {partial.trim() && (
            <label>
              Call it
              <input value={partialLabel} onChange={(e) => setPartialLabel(e.target.value)} maxLength={40} placeholder={isTime ? "within 30 min" : goal === "at_most" ? "under maintenance" : "close"} />
            </label>
          )}
          <span className="mom-muted mom-small mom-span-2">
            A looser second threshold: a day between it and the target is <em>partly met</em>. It counts half for consistency and neither extends nor breaks a streak.
          </span>
        </div>
      )}
      {period === "day" && (
        <fieldset className="mom-fieldset">
          <legend>Days it's due</legend>
          <div className="mom-weekdays">
            {DAYS.map((d, i) => {
              const on = !!(days & (1 << i));
              return (
                <button type="button" key={d} className={on ? "on" : ""} aria-pressed={on} onClick={() => setDays((m) => (m ^ (1 << i)) || m)}>
                  {d}
                </button>
              );
            })}
            <span className="mom-muted mom-small">Other days are days off: they don't break a streak.</span>
          </div>
        </fieldset>
      )}
      <p className="mom-muted mom-small">
        {goal === "none"
          ? `Tracking only: a ${period} counts as consistent when you log something.`
          : checkDaily
            ? "Done every day it's due."
            : avoid
              ? "Log a slip when it happens; a day with nothing logged counts as clean."
              : between
                ? `Goal: between ${target || "…"} and ${targetHi || "…"}${kind === "duration" || isTime ? "" : ` ${unit}`} ${isTime ? "every day it's due" : per}; too little and too much both miss.`
            : isTime
              ? `Goal: ${goal === "at_most" ? "by" : "not before"} ${target || "…"} every day it's due${partialValue != null ? `; ${partial} counts as partly met` : ""}.`
              : `Goal: ${goal === "at_least" ? "at least" : "at most"} ${target || "…"}${kind === "duration" || kind === "check" ? "" : ` ${unit}`} ${kind === "check" ? "times " : ""}${per}${partialValue != null ? `; ${partial}${kind === "duration" || kind === "check" ? "" : ` ${unit}`} counts as partly met` : ""}.`}
      </p>
      <details className="mom-more">
        <summary>More options</summary>
        <div className="mom-form-grid mom-mt">
          {kind !== "check" && kind !== "scale" && !isTime && (
            <label>
              Several entries in a day
              <select value={aggregate || "sum"} onChange={(e) => setAggregate(e.target.value as Aggregate)}>
                {(Object.keys(AGG_WORDS) as Aggregate[]).map((a) => (
                  <option key={a} value={a}>
                    {AGG_WORDS[a]}
                  </option>
                ))}
              </select>
            </label>
          )}
          {kind === "duration" && !link && (
            <label className="mom-span-2">
              Work it out from a bedtime and a wake-up (sleep)
              <span className="mom-inline">
                <select value={deriveBed} onChange={(e) => setDeriveBed(e.target.value ? Number(e.target.value) : "")} aria-label="Bedtime habit">
                  <option value="">Bedtime habit…</option>
                  {timeHabits.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
                <select value={deriveWake} onChange={(e) => setDeriveWake(e.target.value ? Number(e.target.value) : "")} aria-label="Wake-up habit">
                  <option value="">Wake-up habit…</option>
                  {timeHabits.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </span>
            </label>
          )}
          <label className="mom-span-2">
            Other names (for dictation, comma separated)
            <input value={aliases} onChange={(e) => setAliases(e.target.value)} placeholder="e.g. gym, workout" />
          </label>
          <label className="mom-span-2">
            Description
            <input value={description} onChange={(e) => setDescription(e.target.value)} maxLength={300} />
          </label>
        </div>
        <div className="mom-swatches mom-mt" role="radiogroup" aria-label="Colour">
          <span className="mom-muted mom-small">Colour</span>
          {Array.from({ length: 8 }, (_, i) => (
            <button type="button" key={i} role="radio" aria-checked={color === i} aria-label={`Colour ${i + 1}`} className={`mom-swatch-btn ${color === i ? "on" : ""}`} style={{ background: slot(i) }} onClick={() => setColor(i)} />
          ))}
        </div>
      </details>
      <ErrorNote error={error} />
      <div className="mom-row">
        <button type="submit" className="mom-primary" disabled={busy || !name.trim() || !targetOk || !partialOk || !hiOk}>
          {editing ? "Save" : "Create habit"}
        </button>
        <button type="button" className="mom-quiet" onClick={onCancel}>
          Cancel
        </button>
        {editing && onDeleted && (
          <span className="mom-push mom-row">
            {sureDelete ? (
              <>
                <span className="mom-danger-text mom-small">Delete this habit and all its entries? (Archiving keeps them.)</span>
                <button type="button" className="mom-danger-btn" onClick={() => api.deleteHabit(initial.id!).then(onDeleted, (e) => setError(e.message))}>
                  Delete
                </button>
                <button type="button" className="mom-quiet" onClick={() => setSureDelete(false)}>
                  Keep
                </button>
              </>
            ) : (
              <button type="button" className="mom-quiet" onClick={() => setSureDelete(true)}>
                Delete habit
              </button>
            )}
          </span>
        )}
      </div>
    </form>
  );
}

export type { Habit };

/** A stored target as the form shows it: 1h30 for durations, 23:30 for times. */
function toText(kind: Kind | undefined, v: number | null | undefined): string {
  if (v == null) return "";
  return kind === "duration" ? fmtMinutes(v).replace(" ", "") : kind === "time" ? fmtClock(v) : String(v);
}

function fromText(kind: Kind, s: string): number | null {
  if (kind === "duration") return parseDuration(s);
  if (kind === "time") return parseClock(s);
  return s.trim() === "" ? null : Number(s.replace(/,(?=\d{3}\b)/g, ""));
}
