import type { ReactNode } from "react";
import { tint } from "./charts";
import { addDays } from "./format";
import type { Source, State } from "./types";

export function PageHead({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <header className="mom-page-head">
      <div>
        <h1>{title}</h1>
        {sub && <p className="mom-muted">{sub}</p>}
      </div>
      {children && <div className="mom-row">{children}</div>}
    </header>
  );
}

export function ErrorNote({ error }: { error?: string | null }) {
  return error ? <div className="mom-banner mom-banner-error">{error}</div> : null;
}

export type RangeKey = "30d" | "90d" | "6m" | "1y" | "all";
export const RANGES: [RangeKey, string][] = [
  ["30d", "30 days"],
  ["90d", "90 days"],
  ["6m", "6 months"],
  ["1y", "1 year"],
  ["all", "All"],
];

export function rangeFrom(r: RangeKey, today: string): string {
  switch (r) {
    case "30d":
      return addDays(today, -29);
    case "90d":
      return addDays(today, -89);
    case "6m":
      return addDays(today, -182);
    case "1y":
      return addDays(today, -364);
    default:
      return "2000-01-01";
  }
}

export function RangePicker({ value, onChange }: { value: RangeKey; onChange: (r: RangeKey) => void }) {
  return (
    <div className="mom-seg" role="radiogroup" aria-label="Period">
      {RANGES.map(([k, label]) => (
        <button key={k} role="radio" aria-checked={value === k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>
          {label}
        </button>
      ))}
    </div>
  );
}

const SOURCE: Record<Source, [string, string]> = {
  app: ["You", "Logged in the app"],
  claude: ["Claude", "Logged by Claude Code from what you dictated"],
  cli: ["CLI", "Logged from the command line"],
  import: ["Import", "Imported from a file"],
  demo: ["Demo", "Made-up demo data"],
};

export function SourceBadge({ source }: { source: Source }) {
  const [label, title] = SOURCE[source] ?? [source, ""];
  return (
    <span className={`mom-badge src-${source}`} title={title}>
      {label}
    </span>
  );
}

const STATE_WORDS: Record<State, [string, string]> = {
  met: ["✓", "target met"],
  partial: ["~", "partly met"],
  missed: ["✗", "missed"],
  pending: ["…", "in progress"],
  rest: ["–", "day off"],
  away: ["⇢", "away (break)"],
  none: ["·", "no data"],
  before: ["", "before the habit started"],
};

/** A row of the last few periods: a symbol and a fill per state, so it reads without colour. */
export function StateDots({ recent, color }: { recent: { label: string; state: State }[]; color: string }) {
  return (
    <span className="mom-dots" aria-label={recent.map((r) => `${r.label}: ${STATE_WORDS[r.state][1]}`).join(", ")}>
      {recent.map((r, i) => (
        <span key={i} className={`mom-dot-st st-${r.state}`} style={r.state === "met" ? { background: color, borderColor: color } : r.state === "partial" ? { background: tint(color), borderColor: color } : r.state === "pending" ? { borderColor: color } : undefined} title={`${r.label}: ${STATE_WORDS[r.state][1]}`}>
          {r.state === "met" ? "✓" : r.state === "partial" ? "~" : r.state === "away" ? "⇢" : ""}
        </span>
      ))}
    </span>
  );
}

export const stateWord = (s: State | null | undefined) => (s ? STATE_WORDS[s][1] : "");
