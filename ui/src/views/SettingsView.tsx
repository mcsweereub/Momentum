import { useState } from "react";
import type { Shell } from "../App";
import { useApi } from "../api";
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
uv run momentum undo                          # take back the last entry`}</pre>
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
