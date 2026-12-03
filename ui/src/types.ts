// Shapes the backend returns (src/momentum/api/app.py, analytics.py).

export type Kind = "check" | "count" | "amount" | "duration" | "scale";
export type Aggregate = "sum" | "avg" | "last" | "max";
export type Goal = "at_least" | "at_most" | "none";
export type Period = "day" | "week" | "month";
export type Source = "app" | "claude" | "cli" | "demo";
export type State = "met" | "missed" | "pending" | "rest" | "none" | "before";

export interface Habit {
  id: number;
  name: string;
  kind: Kind;
  unit: string;
  aggregate: Aggregate;
  goal: Goal;
  target: number | null;
  period: Period;
  days: number;
  scale_max: number;
  category: string;
  color: number;
  aliases: string[];
  description: string;
  sort: number;
  archived: boolean;
  demo: boolean;
  start_date: string;
  created_at: string;
}

export type HabitInput = Partial<Omit<Habit, "id" | "demo" | "start_date" | "created_at">>;

export interface PeriodRow {
  start: string;
  end: string;
  label: string;
  value: number | null;
  state: State;
  days_logged: number;
  rolling?: number | null;
}

export interface Entry {
  id: number;
  habit_id?: number;
  date: string;
  value: number;
  note: string;
  source: Source;
  created_at: string;
}

export interface EntryRow extends Entry {
  habit_id: number;
  habit: string;
  kind: Kind;
  unit: string;
  color: number;
  scale_max: number;
}

export interface Card {
  habit: Habit;
  target_words: string;
  date: string;
  day_value: number | null;
  due: boolean;
  period: PeriodRow | null;
  progress_words: string;
  remaining: number | null;
  streak: number;
  best_streak: number;
  streak_unit: string;
  consistency_30d: number | null;
  recent: { start: string; label: string; state: State; value: number | null }[];
  entries: Entry[];
  entries_total?: number;
}

export interface Consistency {
  pct: number | null;
  met: number;
  missed: number;
}

export interface TodayData {
  date: string;
  today: string;
  habits: Card[];
  due: number;
  done: number;
}

export interface HabitStats {
  habit: Habit;
  target_words: string;
  range: { from: string; to: string };
  started: string;
  days: { date: string; value: number | null; state: State | null }[];
  periods: PeriodRow[];
  rolling_window: number;
  streak: { current: number; best: number; unit: string };
  consistency: Consistency;
  current: Card;
  stats: {
    total: number | null;
    per_day: number | null;
    per_period: number | null;
    logged_days: number;
    days: number;
    entries: number;
    best_day: { date: string; value: number } | null;
  };
}

export interface ProgressRow extends Card {
  consistency: Consistency;
  trend: { start: string; label: string; pct: number | null }[];
}

export interface ProgressData {
  range: { from: string; to: string };
  consistency: Consistency;
  weeks: { start: string; label: string; met: number; missed: number; pct: number | null }[];
  days: Record<string, { met: number; due: number; pct: number }>;
  habits: ProgressRow[];
  entries: number;
}

export interface Status {
  app: string;
  revision: number;
  today: string;
  habits: number;
  entries: number;
  demo: boolean;
  settings: Settings;
  last_entry: { id: number; date: string; value: number; source: Source; created_at: string; habit: string; habit_id: number } | null;
}

export interface Settings {
  week_start: "mon" | "sun";
}

export interface Template extends HabitInput {
  key: string;
  name: string;
  kind: Kind;
}
