import { useState } from "react";
import type { Shell } from "../App";
import { useApi } from "../api";
import type { ImportResult } from "../types";
import { ErrorNote, PageHead } from "../ui";

export function SettingsView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [error, setError] = useState<string | null>(null);
  const s = shell.status?.settings;

  return (
    <div>
      <PageHead title="Settings & Claude" />
      <ErrorNote error={error} />
      <section className="mom-card">
        <h2>Log by talking to Claude Code</h2>
        <p>
          Tell Claude Code what you did, by typing or dictating, and it updates Momentum for you. Entries it makes show as <span className="mom-badge src-claude">Claude</span> here, and this
          page refreshes by itself.
        </p>
        <h3>Set it up once</h3>
        <ol className="mom-steps">
          <li>
            In a terminal in the Momentum folder, run <code>uv run momentum install-skill</code>. It teaches Claude Code (in any project) how to log your
            habits.
          </li>
          <li>
            In Claude Code, say things like <em>“log 3 glasses of water, a 5k run and mood 7”</em>, <em>“I meditated for 15 minutes yesterday”</em>,{" "}
            <em>“actually I had 6 glasses today, not 8”</em> or <em>“how consistent have I been this month?”</em>
          </li>
          <li>Claude checks your habit list, logs everything in one go, and tells you your progress. It asks before creating a habit you don't track yet.</li>
        </ol>
        <h3>Or use the command line yourself</h3>
        <pre className="mom-pre">{`uv run momentum habits                        # what's tracked
uv run momentum log water=3 running=5.2 meditation=10m mood=7
uv run momentum log exercise --date yesterday --note "legs"
uv run momentum log water 6 --set             # replace today's total
uv run momentum today                         # what's left today
uv run momentum summary --days 30             # streaks and consistency
uv run momentum gaps                          # days nothing was logged this week
uv run momentum away 2026-12-20 2026-12-27 --label Lisbon   # a vacation
uv run momentum insights                      # patterns between habits
uv run momentum undo                          # take back the last entry`}</pre>
        <p className="mom-muted mom-small">
          At the end of each week (its last day and the first days of the next) Today lists the days nothing was logged, and Claude asks about them
          the next time you log. There are no daily reminders.
        </p>
      </section>
      <section className="mom-card">
        <h2>Weeks</h2>
        <label className="mom-inline">
          Weeks start on
          <select value={s?.week_start ?? "mon"} onChange={(e) => api.saveSettings({ week_start: e.target.value as "mon" | "sun" }).then(shell.changed, (x) => setError(x.message))}>
            <option value="mon">Monday</option>
            <option value="sun">Sunday</option>
          </select>
        </label>
        <p className="mom-muted mom-small mom-mt">Weekly targets (“gym 3 times a week”) count from this day.</p>
      </section>
      <ExportImport shell={shell} onError={setError} />
      <section className="mom-card">
        <h2>Demo data</h2>
        {shell.status?.demo ? (
          <button onClick={() => api.clearDemo().then(shell.changed, (x) => setError(x.message))}>Remove demo data</button>
        ) : shell.status?.habits ? (
          <p className="mom-muted">Demo data can only be loaded while there are no habits.</p>
        ) : (
          <button onClick={() => api.loadDemo().then(shell.changed, (x) => setError(x.message))}>Load five months of demo data</button>
        )}
      </section>
      <p className="mom-muted mom-small">Everything stays on this computer, in Momentum's own database.</p>
    </div>
  );
}

function ExportImport({ shell, onError }: { shell: Shell; onError: (e: string | null) => void }) {
  const api = useApi();
  const [csv, setCsv] = useState<string | null>(null);
  const [file, setFile] = useState("");
  const [habit, setHabit] = useState("");
  const [mode, setMode] = useState<"set" | "add">("set");
  const [preview, setPreview] = useState<ImportResult | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const download = (what: "habits" | "training" | "food") =>
    api.exportCsv(what).then((text) => {
      const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `momentum-${what === "habits" ? "" : `${what}-`}${shell.today}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    }, (e) => onError(e.message));
  const body = (dry_run: boolean) => ({ csv: csv ?? "", habit: habit || undefined, mode, dry_run });
  const check = () => api.importCsv(body(true)).then((r) => (setPreview(r), onError(null)), (e) => (setPreview(null), onError(e.message)));
  const run = () =>
    api.importCsv(body(false)).then((r) => {
      setDone(`Imported ${r.logged} day values.`);
      setPreview(null);
      setCsv(null);
      setFile("");
      shell.changed();
    }, (e) => onError(e.message));

  return (
    <section className="mom-card">
      <h2>Export and import</h2>
      <p className="mom-muted mom-small">
        Export every habit entry as a CSV (date, habit, value, note, source, tags), and the workout and food logs as their own files. Import the same format, or a CSV from a
        phone or watch app with a date column and a value column for one habit (steps, weight, resting heart rate).
      </p>
      <div className="mom-row">
        <button onClick={() => download("habits")}>Export CSV</button>
        <button onClick={() => download("training")}>Export workouts</button>
        <button onClick={() => download("food")}>Export food</button>
      </div>
      <div className="mom-form-grid mom-mt">
        <label>
          CSV file
          <input
            type="file"
            accept=".csv,text/csv"
            value={file}
            onChange={(e) => {
              setFile(e.target.value);
              setPreview(null);
              setDone(null);
              e.target.files?.[0]?.text().then(setCsv);
            }}
          />
        </label>
        <label>
          All rows are for
          <select value={habit} onChange={(e) => (setHabit(e.target.value), setPreview(null))}>
            <option value="">(the file has a habit column)</option>
            {shell.habits.map((c) => (
              <option key={c.habit.id} value={c.habit.name}>
                {c.habit.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Days already logged
          <select value={mode} onChange={(e) => (setMode(e.target.value as "set" | "add"), setPreview(null))}>
            <option value="set">Replace them (safe to import twice)</option>
            <option value="add">Add to them</option>
          </select>
        </label>
      </div>
      <div className="mom-row mom-mt">
        <button disabled={!csv} onClick={check}>
          Check
        </button>
        <button className="mom-primary" disabled={!preview || !preview.items} onClick={run}>
          Import {preview ? `${preview.items} day values` : ""}
        </button>
      </div>
      {preview && (
        <p className="mom-muted mom-small mom-mt">
          {preview.rows} rows → {preview.items} day values, e.g. {preview.preview.slice(0, 4).map((p) => `${p.date} ${p.habit} ${p.value}`).join("; ")}
        </p>
      )}
      {done && <p className="mom-small mom-mt">{done}</p>}
    </section>
  );
}
