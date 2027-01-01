// Shapes the backend returns (src/momentum/api/app.py, analytics.py).

export type Kind = "check" | "count" | "amount" | "duration" | "scale" | "time";
export type Aggregate = "sum" | "avg" | "last" | "max";
export type Goal = "at_least" | "at_most" | "between" | "none";
export type Period = "day" | "week" | "month";
export type Source = "app" | "claude" | "cli" | "import" | "demo";
export type State = "met" | "partial" | "missed" | "pending" | "rest" | "away" | "none" | "before";

export type FoodField = "kcal" | "protein" | "carbs" | "fat" | "fibre";
export type Meal = "" | "breakfast" | "lunch" | "dinner" | "snack";

/** Where a habit's values come from, when they aren't logged directly. */
export type Derive =
  | { type: "sleep"; bed: number; wake: number }
  | { type: "food"; field: FoodField }
  | { type: "workout" }
  | { type: "cardio"; field: "km" | "min"; exercise: number | null };

export interface Habit {
  id: number;
  name: string;
  kind: Kind;
  unit: string;
  aggregate: Aggregate;
  goal: Goal;
  target: number | null;
  target_hi: number | null;
  partial: number | null;
  partial_label: string;
  caveat: string;
  derive: Derive | null;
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
  x?: number | null;
  margin?: number | null;
}

export interface Entry {
  id: number;
  habit_id?: number;
  date: string;
  value: number;
  note: string;
  source: Source;
  tags?: string[];
  auto?: boolean;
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
  how_well: string;
  remaining: number | null;
  streak: number;
  best_streak: number;
  streak_unit: string;
  consistency_30d: number | null;
  recent: { start: string; label: string; state: State; value: number | null }[];
  entries: Entry[];
  entries_total?: number;
  away: string | null;
  since_slip: number | null;
}

export interface Consistency {
  pct: number | null;
  met: number;
  partial: number;
  missed: number;
}

export interface TodayData {
  date: string;
  today: string;
  habits: Card[];
  due: number;
  done: number;
  partial: number;
}

export interface HabitStats {
  habit: Habit;
  target_words: string;
  range: { from: string; to: string };
  started: string;
  days: { date: string; value: number | null; x?: number | null; margin?: number | null; state: State | null; away?: string | null }[];
  partial_x?: number | null;
  hi_x?: number | null;
  trend: Trend | null;
  breaks: Break[];
  since_slip: number | null;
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
    margin?: number | null;
    margin_words?: string;
  };
}

export interface ProgressRow extends Card {
  consistency: Consistency;
  trend: { start: string; label: string; pct: number | null }[];
  margin_words?: string;
}

export interface ProgressData {
  range: { from: string; to: string };
  consistency: Consistency;
  weeks: { start: string; label: string; met: number; partial: number; missed: number; pct: number | null }[];
  days: Record<string, { met: number; partial: number; due: number; pct: number }>;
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
  review_dismissed: string;
}

export interface Trend {
  from: string;
  to: string;
  start_value: number;
  end_value: number;
  per_week: number;
  words: string;
  projected: string | null;
}

export interface Break {
  id: number;
  first_day: string;
  last_day: string;
  kind: "vacation" | "sick" | "other";
  label: string;
  habits: number[];
  demo: boolean;
  words?: string;
}

export interface Routine {
  id: number;
  name: string;
  aliases: string[];
  items: { habit_id: number; value: string | null }[];
  done?: boolean;
}

export interface Review {
  week_start: string;
  week_end: string;
  label: string;
  due: boolean;
  dismissed: boolean;
  gaps: { habit: Habit; days: string[]; week: boolean }[];
  missing_days: number;
}

export interface Insight {
  words: string;
  lag: number;
  yes: number;
  no: number;
  n_yes: number;
  n_no: number;
  strength: number;
  how: "mean" | "rate";
  factor: { type: "habit" | "tag"; id?: number; name: string };
  outcome: { id: number; name: string; color: number };
}

export interface QuickResult {
  items: { habit: string; habit_id?: number; value: string | null; piece: string; routine?: boolean }[];
  problems: string[];
  logged: { habit: string; date: string; value?: string }[];
}

export interface ImportResult {
  rows: number;
  items: number;
  logged: number;
  preview: { habit: string; date: string; value: string }[];
}

export interface Template extends HabitInput {
  key: string;
  name: string;
  kind: Kind;
}

export interface Exercise {
  id: number;
  name: string;
  kind: "strength" | "cardio";
  muscle: string;
  aliases: string[];
}

export interface SetRow {
  id: number;
  date: string;
  reps: number | null;
  weight: number | null;
  distance: number | null;
  minutes: number | null;
  heart_rate: number | null;
  note: string;
  source: Source;
}

/** One exercise on one day: strength has sets/reps/volume, cardio distance/minutes/pace. */
export interface ExerciseDay {
  words: string;
  rows: SetRow[];
  sets?: number;
  reps?: number;
  volume?: number;
  weight?: number | null;
  e1rm?: number | null;
  distance?: number | null;
  minutes?: number | null;
  pace?: number | null;
}

export type Bests = Partial<Record<"weight" | "e1rm" | "reps" | "distance" | "minutes" | "pace", number>>;

export interface TrainingData {
  range: { from: string; to: string };
  weeks: { start: string; label: string; days: number; sets: number; volume: number; cardio_km: number; cardio_min: number }[];
  days: { date: string; exercises: (ExerciseDay & { exercise: string; exercise_id: number; kind: Exercise["kind"] })[] }[];
  exercises: (Exercise & { last: string | null; sessions: number; bests: Bests })[];
  catalogue: string[];
}

export interface ExerciseHistory {
  exercise: Exercise;
  bests: Bests;
  days: (ExerciseDay & { date: string })[];
}

export type Macros = Record<FoodField, number | null>;

export interface Food extends Macros {
  id: number;
  name: string;
  serving: string;
  kcal: number;
}

export interface Eaten extends Macros {
  id: number;
  date: string;
  meal: Meal;
  name: string;
  servings: number;
  estimated: number;
  source: Source;
}

export type FoodTotals = Macros & { items: number; missing: Partial<Record<FoodField, number>> };

export interface FoodDay {
  date: string;
  items: Eaten[];
  totals: FoodTotals;
  targets: Partial<Record<FoodField, Card>>;
  foods: Food[];
}

export interface FoodTrend {
  days: (FoodTotals & { date: string })[];
  average: Macros;
  logged_days: number;
}

export type FoodInput = { name: string; servings?: number } & Partial<Record<FoodField, number>>;
