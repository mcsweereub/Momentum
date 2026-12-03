import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { DataTable, slot } from "../charts";
import { ErrorNote, PageHead, RangePicker, rangeFrom, type RangeKey } from "../ui";

/** Patterns between habits (and entry tags), worded plainly, with how many days each side rests on. */
export function InsightsView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [range, setRange] = useState<RangeKey>("90d");
  const from = rangeFrom(range, shell.today);
  const { data, error, loading } = useLoad(() => api.insights(from), [from, shell.version]);
  const rows = data?.insights ?? [];
  return (
    <div className={loading ? "is-loading" : ""}>
      <PageHead title="Insights" sub="How your habits move together. Patterns, not proof: a link can run either way, or come from something else.">
        <RangePicker value={range} onChange={setRange} />
      </PageHead>
      <ErrorNote error={error} />
      {data && rows.length === 0 && (
        <section className="mom-card">
          <p className="mom-muted">
            No clear patterns in this period yet. They need a few weeks of daily logs on at least two habits with targets (or tagged entries), and a
            difference big enough to notice.
          </p>
        </section>
      )}
      {rows.length > 0 && (
        <section className="mom-card">
          <ul className="mom-insights">
            {rows.map((r, i) => (
              <li key={i}>
                <span className="mom-dot" style={{ background: slot(r.outcome.color) }} />
                <div>
                  <p>{r.words}</p>
                  <p className="mom-muted mom-small">
                    {r.n_yes} days against {r.n_no} · {Math.abs(r.strength) >= 1.2 ? "a strong" : Math.abs(r.strength) >= 0.8 ? "a clear" : "a moderate"} difference
                    {r.lag ? " · the day after" : ""}
                  </p>
                </div>
              </li>
            ))}
          </ul>
          <details className="mom-more mom-mt">
            <summary>As a table</summary>
            <DataTable
              rows={rows}
              columns={[
                { label: "When", value: (r) => (r.factor.type === "tag" ? `tagged '${r.factor.name}'` : r.factor.name) },
                { label: "Habit", value: (r) => r.outcome.name + (r.lag ? " (next day)" : "") },
                { label: "Days with / without", value: (r) => `${r.n_yes} / ${r.n_no}`, num: true },
                { label: "Strength", value: (r) => r.strength.toFixed(1), num: true },
              ]}
            />
          </details>
        </section>
      )}
    </div>
  );
}
