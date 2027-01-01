import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useApi } from "./api";
import { slot } from "./charts";
import { timeAgo } from "./format";
import type { Card, Status } from "./types";
import { HabitView } from "./views/HabitView";
import { HabitsView } from "./views/HabitsView";
import { HistoryView } from "./views/HistoryView";
import { InsightsView } from "./views/InsightsView";
import { PlanView } from "./views/PlanView";
import { ProgressView } from "./views/ProgressView";
import { SettingsView } from "./views/SettingsView";
import { FoodView } from "./views/FoodView";
import { TodayView } from "./views/TodayView";
import { TrainingView } from "./views/TrainingView";

export type View = "today" | "progress" | "insights" | "habit" | "habits" | "plan" | "history" | "settings" | "training" | "food";

/** Shared across views. `version` bumps whenever data changes (here, or from the CLI / Claude
 *  Code, noticed by polling the backend's revision), so every view reloads the same numbers. */
export interface Shell {
  status: Status | null;
  today: string;
  weekStart: number;
  version: number;
  changed: () => void;
  habits: Card[];
  go: (view: View, habitId?: number) => void;
  habitId: number | null;
}

const NAV: { view: View; label: string; section?: string }[] = [
  { view: "today", label: "Today", section: "Track" },
  { view: "progress", label: "Progress" },
  { view: "insights", label: "Insights" },
  { view: "training", label: "Training", section: "Fitness" },
  { view: "food", label: "Food" },
  { view: "habits", label: "Habits", section: "Manage" },
  { view: "plan", label: "Breaks & routines" },
  { view: "history", label: "History" },
  { view: "settings", label: "Settings & Claude" },
];

const POLL_MS = 4000;

export function App({ initialView }: { navigate?: (appId: string, path: string) => void; initialView?: string }) {
  const api = useApi();
  // "habit:3" opens a habit's page (the hub can link straight to one)
  const linked = /^habit:(\d+)$/.exec(initialView ?? "");
  const [view, setView] = useState<View>(() => (linked ? "habit" : NAV.some((n) => n.view === initialView) ? (initialView as View) : "today"));
  const [habitId, setHabitId] = useState<number | null>(linked ? Number(linked[1]) : null);
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [habits, setHabits] = useState<Card[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const rev = useRef<number | null>(null);

  // Our own writes: take the new revision as seen, so the poll doesn't announce them.
  const changed = useCallback(() => {
    api.status().then((s) => {
      rev.current = s.revision;
      setStatus(s);
    }, () => undefined);
    setVersion((v) => v + 1);
  }, [api]);

  useEffect(() => {
    let alive = true;
    const poll = () =>
      api.status().then(
        (s) => {
          if (!alive) return;
          setError(null);
          setStatus(s);
          if (rev.current !== null && s.revision !== rev.current) {
            const e = s.last_entry;
            if (e && (e.source === "claude" || e.source === "cli")) {
              setNotice(`${e.source === "claude" ? "Claude" : "The command line"} logged ${e.habit} (${timeAgo(e.created_at)}).`);
            }
            setVersion((v) => v + 1);
          }
          rev.current = s.revision;
        },
        (e) => alive && setError(String(e?.message ?? e)),
      );
    poll();
    const t = window.setInterval(() => document.visibilityState !== "hidden" && poll(), POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [api]);

  useEffect(() => {
    api.habits().then((r) => setHabits(r.habits), () => undefined);
  }, [api, version]);

  useEffect(() => {
    if (!notice) return;
    const t = window.setTimeout(() => setNotice(null), 8000);
    return () => window.clearTimeout(t);
  }, [notice]);

  const today = status?.today ?? "";
  const shell: Shell = useMemo(
    () => ({
      status,
      today,
      weekStart: status?.settings.week_start === "sun" ? 6 : 0,
      version,
      changed,
      habits,
      go: (v, id) => {
        if (id != null) setHabitId(id);
        setView(v);
      },
      habitId,
    }),
    [status, today, version, changed, habits, habitId],
  );

  const empty = status != null && status.habits === 0;

  return (
    <div className="mom-shell">
      <nav className="mom-nav" aria-label="Momentum">
        <div className="mom-brand">
          <span className="mom-logo" aria-hidden="true">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 12h4l3 -8l4 16l3 -8h4" />
            </svg>
          </span>
          Momentum
        </div>
        {NAV.map((n) => (
          <div key={n.view} className="mom-nav-group">
            {n.section && <div className="mom-nav-section">{n.section}</div>}
            <button className={view === n.view ? "on" : ""} aria-current={view === n.view ? "page" : undefined} onClick={() => shell.go(n.view)}>
              {n.label}
            </button>
            {n.view === "progress" && habits.length > 0 && (
              <ul className="mom-nav-habits" aria-label="Habits">
                {habits.map((c) => (
                  <li key={c.habit.id}>
                    <button className={view === "habit" && habitId === c.habit.id ? "on" : ""} onClick={() => shell.go("habit", c.habit.id)}>
                      <span className="mom-dot" style={{ background: slot(c.habit.color) }} />
                      <span className="mom-nav-name">{c.habit.name}</span>
                      {c.streak > 1 && (
                        <span className="mom-nav-streak" title={`${c.streak}-${c.streak_unit} streak`}>
                          {c.streak}
                        </span>
                      )}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
        <div className="mom-nav-foot">
          {status && (
            <span className="mom-muted">
              {status.habits} habits · {status.entries.toLocaleString("en-GB")} entries
            </span>
          )}
        </div>
      </nav>
      <main className="mom-main">
        {error && <div className="mom-banner mom-banner-error">Can't reach the Momentum backend: {error}</div>}
        {notice && (
          <div className="mom-banner mom-banner-info" role="status">
            {notice}
            <button className="mom-link mom-push" onClick={() => setNotice(null)}>
              Dismiss
            </button>
          </div>
        )}
        {status?.demo && (
          <div className="mom-banner mom-banner-demo">
            <strong>Demo data.</strong> These habits and entries are made up.{" "}
            <button className="mom-link" onClick={() => api.clearDemo().then(changed)}>
              Remove demo data
            </button>
          </div>
        )}
        {!status ? null : empty && !["habits", "settings", "training", "food"].includes(view) ? (
          <Welcome onCreate={() => shell.go("habits")} onDemo={() => api.loadDemo().then(changed)} />
        ) : (
          <>
            {view === "today" && <TodayView shell={shell} />}
            {view === "training" && <TrainingView shell={shell} />}
            {view === "food" && <FoodView shell={shell} />}
            {view === "progress" && <ProgressView shell={shell} />}
            {view === "insights" && <InsightsView shell={shell} />}
            {view === "plan" && <PlanView shell={shell} />}
            {view === "habit" && habitId != null && <HabitView shell={shell} habitId={habitId} />}
            {view === "habits" && <HabitsView shell={shell} />}
            {view === "history" && <HistoryView shell={shell} />}
            {view === "settings" && <SettingsView shell={shell} />}
          </>
        )}
      </main>
    </div>
  );
}

function Welcome({ onCreate, onDemo }: { onCreate: () => void; onDemo: () => void }) {
  return (
    <div className="mom-welcome mom-card">
      <h1>Build habits you can see</h1>
      <p>
        Momentum tracks anything you want to do more of, or less of: things you do or don't do, counts, amounts, durations and how you feel. It
        shows your streaks and how consistent you've been over time.
      </p>
      <ol>
        <li>Add a few habits (there are ready-made ones for water, sleep, exercise, reading and more).</li>
        <li>Log them here each day, or just tell Claude Code ("log 3 glasses of water and a 20 minute walk").</li>
        <li>Watch the Progress page fill in.</li>
      </ol>
      <div className="mom-row">
        <button className="mom-primary" onClick={onCreate}>
          Add your first habits
        </button>
        <button onClick={onDemo}>Look around with demo data</button>
      </div>
    </div>
  );
}
