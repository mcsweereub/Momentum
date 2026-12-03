import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { slot } from "../charts";
import { addDays, longDate, shortDate } from "../format";
import type { Break, Routine } from "../types";
import { ErrorNote, PageHead } from "../ui";

const KIND_WORDS: Record<Break["kind"], string> = { vacation: "Vacation", sick: "Sick", other: "Other" };

/** Breaks (vacations, sick days: days that count neither way) and routines (several habits logged at once). */
export function PlanView({ shell }: { shell: Shell }) {
  return (
    <div>
      <PageHead title="Breaks & routines" sub="Time away that shouldn't count against you, and habits you log together." />
      <Breaks shell={shell} />
      <Routines shell={shell} />
    </div>
  );
}

function Breaks({ shell }: { shell: Shell }) {
  const api = useApi();
  const { data } = useLoad(() => api.breaks(), [shell.version]);
  const [first, setFirst] = useState(shell.today);
  const [last, setLast] = useState(addDays(shell.today, 6));
  const [kind, setKind] = useState<Break["kind"]>("vacation");
  const [label, setLabel] = useState("");
  const [only, setOnly] = useState<number[]>([]);
  const [error, setError] = useState<string | null>(null);
  const breaks = data?.breaks ?? [];
  const upcoming = breaks.filter((b) => b.last_day >= shell.today);
  const past = breaks.filter((b) => b.last_day < shell.today).reverse();

  const add = () => {
    setError(null);
    api.addBreak({ first_day: first, last_day: last, kind, label: label.trim(), habits: only }).then(() => {
      setLabel("");
      setOnly([]);
      shell.changed();
    }, (e) => setError(e.message));
  };

  const list = (rows: Break[]) => (
    <ul className="mom-plain-list">
      {rows.map((b) => (
        <li key={b.id} className="mom-row">
          <span className="mom-badge">{KIND_WORDS[b.kind]}</span>
          <span>
            {b.first_day === b.last_day ? longDate(b.first_day) : `${shortDate(b.first_day)} – ${longDate(b.last_day)}`}
            {b.label && ` · ${b.label}`}
          </span>
          <span className="mom-muted mom-small">{b.habits.length ? shell.habits.filter((c) => b.habits.includes(c.habit.id)).map((c) => c.habit.name).join(", ") : "all habits"}</span>
          {b.demo && <span className="mom-badge">demo</span>}
          <button className="mom-quiet mom-small mom-push" onClick={() => api.deleteBreak(b.id).then(shell.changed, (e) => setError(e.message))} aria-label="Remove break">
            ✕
          </button>
        </li>
      ))}
    </ul>
  );

  return (
    <section className="mom-card">
      <h2>Breaks</h2>
      <p className="mom-muted mom-small">
        Days on a break count neither for nor against a habit: streaks carry on, consistency ignores them, and the end-of-week review won't ask about them. A
        weekly target shrinks to the days you were around. Anything you still log on a break counts if it met the target.
      </p>
      <form
        className="mom-form"
        onSubmit={(e) => {
          e.preventDefault();
          add();
        }}
      >
        <div className="mom-form-grid">
          <label>
            From
            <input type="date" value={first} onChange={(e) => setFirst(e.target.value)} required />
          </label>
          <label>
            To
            <input type="date" value={last} min={first} onChange={(e) => setLast(e.target.value)} required />
          </label>
          <label>
            Kind
            <select value={kind} onChange={(e) => setKind(e.target.value as Break["kind"])}>
              <option value="vacation">Vacation</option>
              <option value="sick">Sick</option>
              <option value="other">Other</option>
            </select>
          </label>
          <label>
            Note
            <input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={60} placeholder="Lisbon, flu…" />
          </label>
        </div>
        <fieldset className="mom-fieldset">
          <legend>Applies to</legend>
          <div className="mom-chips">
            <button type="button" className={`mom-chip ${only.length === 0 ? "on" : ""}`} aria-pressed={only.length === 0} onClick={() => setOnly([])}>
              All habits
            </button>
            {shell.habits.map((c) => {
              const on = only.includes(c.habit.id);
              return (
                <button type="button" key={c.habit.id} className={`mom-chip ${on ? "on" : ""}`} aria-pressed={on} onClick={() => setOnly((o) => (on ? o.filter((x) => x !== c.habit.id) : [...o, c.habit.id]))}>
                  <span className="mom-dot" style={{ background: slot(c.habit.color) }} /> {c.habit.name}
                </button>
              );
            })}
          </div>
        </fieldset>
        <ErrorNote error={error} />
        <div className="mom-row">
          <button type="submit" className="mom-primary">
            Add break
          </button>
        </div>
      </form>
      {upcoming.length > 0 && (
        <>
          <h3 className="mom-mt">Now and coming up</h3>
          {list(upcoming)}
        </>
      )}
      {past.length > 0 && (
        <details className="mom-more mom-mt">
          <summary>Past breaks ({past.length})</summary>
          {list(past)}
        </details>
      )}
    </section>
  );
}

function Routines({ shell }: { shell: Shell }) {
  const api = useApi();
  const { data } = useLoad(() => api.routines(), [shell.version]);
  const [editing, setEditing] = useState<Routine | "new" | null>(null);
  const routines = data?.routines ?? [];
  const names = new Map(shell.habits.map((c) => [c.habit.id, c.habit]));
  return (
    <section className="mom-card">
      <h2>Routines</h2>
      <p className="mom-muted mom-small">
        A routine logs several habits in one go: a button on Today, or say its name to Claude ("did my evening routine").
      </p>
      <ul className="mom-plain-list">
        {routines.map((r) => (
          <li key={r.id} className="mom-row">
            <strong>{r.name}</strong>
            <span className="mom-muted mom-small">
              {r.items.map((i) => `${names.get(i.habit_id)?.name ?? "?"}${i.value ? ` ${i.value}` : ""}`).join(" · ")}
              {r.aliases.length > 0 && ` (also: ${r.aliases.join(", ")})`}
            </span>
            <button className="mom-quiet mom-small mom-push" onClick={() => setEditing(r)}>
              Edit
            </button>
          </li>
        ))}
      </ul>
      {editing ? (
        <RoutineForm key={editing === "new" ? "new" : editing.id} shell={shell} initial={editing === "new" ? null : editing} onDone={() => setEditing(null)} />
      ) : (
        <button className="mom-mt" onClick={() => setEditing("new")}>
          New routine
        </button>
      )}
    </section>
  );
}

function RoutineForm({ shell, initial, onDone }: { shell: Shell; initial: Routine | null; onDone: () => void }) {
  const api = useApi();
  const [name, setName] = useState(initial?.name ?? "");
  const [aliases, setAliases] = useState((initial?.aliases ?? []).join(", "));
  const [items, setItems] = useState<Record<number, string | null>>(() => Object.fromEntries((initial?.items ?? []).map((i) => [i.habit_id, i.value])));
  const [error, setError] = useState<string | null>(null);
  const body = () => ({
    name: name.trim(),
    aliases: aliases.split(",").map((a) => a.trim()).filter(Boolean),
    items: Object.entries(items).map(([id, value]) => ({ habit_id: Number(id), value: value?.trim() || null })),
  });
  const save = () =>
    (initial ? api.updateRoutine(initial.id, body()) : api.createRoutine(body())).then(() => {
      shell.changed();
      onDone();
    }, (e) => setError(e.message));
  return (
    <form
      className="mom-form mom-mt"
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      <div className="mom-form-grid">
        <label>
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} required placeholder="Evening routine" />
        </label>
        <label>
          Other names (comma separated)
          <input value={aliases} onChange={(e) => setAliases(e.target.value)} placeholder="wind down, bedtime routine" />
        </label>
      </div>
      <fieldset className="mom-fieldset">
        <legend>Habits in it</legend>
        <div className="mom-routine-items">
          {shell.habits.map((c) => {
            const h = c.habit;
            const on = h.id in items;
            const needsValue = h.kind !== "check" && h.kind !== "count";
            return (
              <div key={h.id} className="mom-row">
                <label className="mom-inline">
                  <input
                    type="checkbox"
                    checked={on}
                    onChange={() =>
                      setItems((it) => {
                        const next = { ...it };
                        if (on) delete next[h.id];
                        else next[h.id] = null;
                        return next;
                      })
                    }
                  />
                  {h.name}
                </label>
                {on && h.kind !== "check" && (
                  <input
                    className="mom-num"
                    value={items[h.id] ?? ""}
                    onChange={(e) => setItems((it) => ({ ...it, [h.id]: e.target.value }))}
                    placeholder={h.kind === "duration" ? "10m" : h.kind === "time" ? "23:00" : h.kind === "count" ? "1" : h.unit || "value"}
                    aria-label={`${h.name} value`}
                    required={needsValue}
                  />
                )}
              </div>
            );
          })}
        </div>
      </fieldset>
      <ErrorNote error={error} />
      <div className="mom-row">
        <button type="submit" className="mom-primary" disabled={!name.trim() || Object.keys(items).length === 0}>
          {initial ? "Save" : "Create routine"}
        </button>
        <button type="button" className="mom-quiet" onClick={onDone}>
          Cancel
        </button>
        {initial && (
          <button type="button" className="mom-quiet mom-push" onClick={() => api.deleteRoutine(initial.id).then(() => (shell.changed(), onDone()), (e) => setError(e.message))}>
            Delete routine
          </button>
        )}
      </div>
    </form>
  );
}
