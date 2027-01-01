import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { Break, Card, Entry, EntryRow, Habit, HabitInput, HabitStats, ImportResult, Insight, ProgressData, QuickResult, Review, Routine, Settings, Status, Template, TodayData } from "./types";
import type { ExerciseHistory, FoodDay, FoodInput, FoodTrend, Meal, TrainingData } from "./types";

type Query = Record<string, string | number | boolean | null | undefined>;

function qs(q?: Query): string {
  if (!q) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** The server answered with an error. Anything else thrown by a call means it never answered. */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export function createApi(base: string, token?: string, timeoutMs?: number) {
  const headers: Record<string, string> = token ? { "X-Hub-Token": token } : {};

  async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
    const r = await fetch(base + path, {
      method,
      headers: body === undefined ? headers : { ...headers, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: timeoutMs ? AbortSignal.timeout(timeoutMs) : undefined,
    });
    if (!r.ok) {
      let msg = (await r.text()).slice(0, 400);
      try {
        const j = JSON.parse(msg);
        const d = j.detail;
        msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((e: { msg: string }) => e.msg).join("; ") : msg;
      } catch {
        /* not JSON */
      }
      throw new ApiError(msg || `${r.status}`, r.status);
    }
    return r.json() as Promise<T>;
  }
  const get = <T,>(path: string, q?: Query) => call<T>("GET", path + qs(q));

  return {
    status: () => get<Status>("/api/status"),
    saveSettings: (s: Partial<Settings>) => call<{ settings: Settings }>("PUT", "/api/settings", s),

    templates: () => get<{ templates: Template[] }>("/api/templates"),
    habits: (archived = false) => get<{ habits: Card[] }>("/api/habits", { archived }),
    createHabit: (h: HabitInput) => call<{ habit: Habit }>("POST", "/api/habits", h),
    updateHabit: (id: number, h: HabitInput) => call<{ habit: Habit }>("PUT", `/api/habits/${id}`, h),
    deleteHabit: (id: number) => call<{ ok: boolean }>("DELETE", `/api/habits/${id}`),
    reorder: (ids: number[]) => call<{ ok: boolean }>("PUT", "/api/habits-order", { ids }),
    stats: (id: number, date_from: string, date_to?: string) => get<HabitStats>(`/api/habits/${id}/stats`, { date_from, date_to }),

    today: (day?: string) => get<TodayData>("/api/today", { day }),
    log: (habit_id: number, value: number | null, opts: { date?: string; note?: string; mode?: "add" | "set"; tags?: string[]; client_id?: string } = {}) =>
      call<{ entry: Entry | null; day_value: number | null; card: Card }>("POST", "/api/entries", { habit_id, value, ...opts }),
    entries: (q: Query) => get<{ entries: EntryRow[]; total: number }>("/api/entries", q),
    updateEntry: (id: number, body: { value?: number; note?: string; date?: string }) => call<{ entry: Entry }>("PATCH", `/api/entries/${id}`, body),
    deleteEntry: (id: number) => call<{ ok: boolean }>("DELETE", `/api/entries/${id}`),

    progress: (date_from: string, date_to?: string) => get<ProgressData>("/api/progress", { date_from, date_to }),

    quick: (text: string, opts: { date?: string; dry_run?: boolean; tags?: string[]; client_id?: string } = {}) => call<QuickResult>("POST", "/api/quick", { text, ...opts }),
    tags: () => get<{ tags: { tag: string; n: number }[] }>("/api/tags"),

    routines: (day?: string) => get<{ routines: Routine[] }>("/api/routines", { day }),
    createRoutine: (r: Omit<Routine, "id" | "done">) => call<{ routine: Routine }>("POST", "/api/routines", r),
    updateRoutine: (id: number, r: Omit<Routine, "id" | "done">) => call<{ routine: Routine }>("PUT", `/api/routines/${id}`, r),
    deleteRoutine: (id: number) => call<{ ok: boolean }>("DELETE", `/api/routines/${id}`),
    logRoutine: (id: number, date?: string, client_id?: string) => call<{ logged: { habit: string }[] }>("POST", `/api/routines/${id}/log`, { date, client_id }),

    breaks: () => get<{ breaks: Break[] }>("/api/breaks"),
    addBreak: (b: Omit<Break, "id" | "demo" | "words">) => call<{ break: Break }>("POST", "/api/breaks", b),
    deleteBreak: (id: number) => call<{ ok: boolean }>("DELETE", `/api/breaks/${id}`),

    review: (week?: string) => get<Review>("/api/review", { week }),
    insights: (date_from: string) => get<{ insights: Insight[]; factors: number; outcomes: number }>("/api/insights", { date_from }),
    exportCsv: async (what: "habits" | "training" | "food" = "habits") => {
      const r = await fetch(`${base}/api/export.csv?what=${what}`, { headers });
      if (!r.ok) throw new Error(`${r.status}`);
      return r.text();
    },
    importCsv: (body: { csv: string; habit?: string; date_col?: string; value_col?: string; mode?: "add" | "set"; dry_run?: boolean }) =>
      call<ImportResult>("POST", "/api/import", body),

    training: (date_from: string) => get<TrainingData>("/api/training", { date_from }),
    logWorkout: (items: { exercise: string; sets: string }[], opts: { date?: string; new?: boolean } = {}) =>
      call<{ logged: { exercise: string; words: string; records: string[] }[] }>("POST", "/api/training", { items, ...opts }),
    deleteSet: (id: number) => call<{ ok: boolean }>("DELETE", `/api/training/${id}`),
    exercise: (id: number) => get<ExerciseHistory>(`/api/exercises/${id}`),
    food: (on: string) => get<FoodDay>("/api/food", { on }),
    foodTrend: (date_from: string) => get<FoodTrend>("/api/food/trend", { date_from }),
    eat: (items: FoodInput[], opts: { date?: string; meal?: Meal; save?: boolean } = {}) => call<{ date: string }>("POST", "/api/food", { items, ...opts }),
    deleteEaten: (id: number) => call<{ ok: boolean }>("DELETE", `/api/food/${id}`),
    forgetFood: (id: number) => call<{ ok: boolean }>("DELETE", `/api/foods/${id}`),
    setTargets: (t: Record<string, number>) => call<{ habits: Habit[] }>("PUT", "/api/food-targets", t),

    loadDemo: () => call<{ habits: number; entries: number }>("POST", "/api/demo"),
    clearDemo: () => call<{ habits_removed: number }>("DELETE", "/api/demo"),
  };
}

export type Api = ReturnType<typeof createApi>;
export const ApiContext = createContext<Api | null>(null);

export function useApi(): Api {
  const api = useContext(ApiContext);
  if (!api) throw new Error("useApi outside MomentumModule");
  return api;
}

/** Tiny fetch hook: { data, error, loading, reload }. On reload the previous data stays on screen
 *  (charts dim while loading instead of flashing a skeleton). */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: true });
  const [tick, setTick] = useState(0);
  const seq = useRef(0);
  useEffect(() => {
    const mine = ++seq.current;
    setState((s) => ({ ...s, loading: true }));
    load().then(
      (data) => mine === seq.current && setState({ data, loading: false, error: undefined }),
      (e) => mine === seq.current && setState((s) => ({ ...s, error: String(e?.message ?? e), loading: false })),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { ...state, reload: () => setTick((t) => t + 1) };
}
