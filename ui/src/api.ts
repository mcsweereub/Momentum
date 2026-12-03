import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { Card, EntryRow, Habit, HabitInput, HabitStats, ProgressData, Settings, Status, Template, TodayData, Entry } from "./types";

type Query = Record<string, string | number | boolean | null | undefined>;

function qs(q?: Query): string {
  if (!q) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export function createApi(base: string, token?: string) {
  const headers: Record<string, string> = token ? { "X-Hub-Token": token } : {};

  async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
    const r = await fetch(base + path, {
      method,
      headers: body === undefined ? headers : { ...headers, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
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
      throw new Error(msg || `${r.status}`);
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
    log: (habit_id: number, value: number | null, opts: { date?: string; note?: string; mode?: "add" | "set" } = {}) =>
      call<{ entry: Entry | null; day_value: number | null; card: Card }>("POST", "/api/entries", { habit_id, value, ...opts }),
    entries: (q: Query) => get<{ entries: EntryRow[]; total: number }>("/api/entries", q),
    updateEntry: (id: number, body: { value?: number; note?: string; date?: string }) => call<{ entry: Entry }>("PATCH", `/api/entries/${id}`, body),
    deleteEntry: (id: number) => call<{ ok: boolean }>("DELETE", `/api/entries/${id}`),

    progress: (date_from: string, date_to?: string) => get<ProgressData>("/api/progress", { date_from, date_to }),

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
