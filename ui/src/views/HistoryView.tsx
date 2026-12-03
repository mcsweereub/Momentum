import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { slot } from "../charts";
import { fmtValue, longDate, parseInput, timeAgo } from "../format";
import type { EntryRow, Source } from "../types";
import { ErrorNote, PageHead, SourceBadge } from "../ui";

const PAGE = 100;

export function HistoryView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [habit, setHabit] = useState<number | "">("");
  const [source, setSource] = useState<Source | "">("");
  const [limit, setLimit] = useState(PAGE);
  const [error, setError] = useState<string | null>(null);
  const { data, loading } = useLoad(() => api.entries({ habit_id: habit === "" ? undefined : habit, source: source || undefined, limit }), [habit, source, limit, shell.version]);

  return (
    <div className={loading && data ? "is-loading" : ""}>
      <PageHead title="History" sub="Every entry, newest first. Fix a value or take an entry back." />
      <div className="mom-filters">
        <select value={habit} onChange={(e) => setHabit(e.target.value === "" ? "" : Number(e.target.value))} aria-label="Habit">
          <option value="">All habits</option>
          {shell.habits.map((c) => (
            <option key={c.habit.id} value={c.habit.id}>
              {c.habit.name}
            </option>
          ))}
        </select>
        <div className="mom-seg" role="radiogroup" aria-label="Logged by">
          {(["", "app", "claude", "cli"] as const).map((s) => (
            <button key={s} role="radio" aria-checked={source === s} className={source === s ? "on" : ""} onClick={() => setSource(s)}>
              {s === "" ? "Anyone" : s === "app" ? "You" : s === "claude" ? "Claude" : "CLI"}
            </button>
          ))}
        </div>
        {data && <span className="mom-muted">{data.total.toLocaleString("en-GB")} entries</span>}
      </div>
      <ErrorNote error={error} />
      {data && (
        <div className="mom-card">
          <table className="mom-table">
            <thead>
              <tr>
                <th>Day</th>
                <th>Habit</th>
                <th className="num">Value</th>
                <th>Note</th>
                <th>By</th>
                <th>Logged</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.entries.map((e) => (
                <Row key={e.id} e={e} onError={setError} onChanged={shell.changed} />
              ))}
            </tbody>
          </table>
          {data.entries.length === 0 && <p className="mom-muted mom-pad">Nothing logged yet.</p>}
          {data.total > data.entries.length && (
            <button className="mom-link mom-mt" onClick={() => setLimit((l) => l + PAGE)}>
              Show more
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function Row({ e, onError, onChanged }: { e: EntryRow; onError: (s: string | null) => void; onChanged: () => void }) {
  const api = useApi();
  const [edit, setEdit] = useState(false);
  const [value, setValue] = useState(String(e.value));
  const [note, setNote] = useState(e.note);
  const v = parseInput(e, value);
  const save = () =>
    api.updateEntry(e.id, { value: e.kind === "check" ? undefined : v ?? undefined, note }).then(
      () => {
        setEdit(false);
        onError(null);
        onChanged();
      },
      (x) => onError(x.message),
    );
  return (
    <tr>
      <td className="mom-nowrap">{longDate(e.date)}</td>
      <td>
        <span className="mom-dot" style={{ background: slot(e.color) }} />
        {e.habit}
      </td>
      <td className="num">
        {edit && e.kind !== "check" ? <input className="mom-num" value={value} onChange={(x) => setValue(x.target.value)} aria-label="Value" /> : e.kind === "check" ? "done" : fmtValue(e, e.value)}
      </td>
      <td className="mom-muted">{edit ? <input value={note} onChange={(x) => setNote(x.target.value)} maxLength={500} aria-label="Note" /> : (
        <>
          {e.note}
          {e.tags?.length ? <span className="mom-small"> #{e.tags.join(" #")}</span> : null}
          {e.auto ? <span className="mom-small"> (worked out)</span> : null}
        </>
      )}</td>
      <td>
        <SourceBadge source={e.source} />
      </td>
      <td className="mom-muted mom-small mom-nowrap">{timeAgo(e.created_at)}</td>
      <td className="mom-row-actions">
        {edit ? (
          <>
            <button className="mom-small" onClick={save} disabled={e.kind !== "check" && v == null}>
              Save
            </button>
            <button className="mom-quiet mom-small" onClick={() => setEdit(false)}>
              Cancel
            </button>
          </>
        ) : (
          <>
            <button className="mom-quiet mom-small" onClick={() => setEdit(true)}>
              Edit
            </button>
            <button className="mom-quiet mom-small" onClick={() => api.deleteEntry(e.id).then(onChanged, (x) => onError(x.message))} aria-label="Delete entry">
              ✕
            </button>
          </>
        )}
      </td>
    </tr>
  );
}
