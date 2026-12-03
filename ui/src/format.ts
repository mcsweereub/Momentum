// Words and numbers, matching the backend's habits.fmt_value so the app and the CLI say the same thing.
import { fmtMinutes } from "./charts/scale";
import type { Habit, Kind } from "./types";

const NUM = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 2 });
const NUM1 = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

export const fmtNumber = (v: number) => NUM.format(v);

export function fmtValue(h: Pick<Habit, "kind" | "unit" | "scale_max">, v: number | null | undefined, unit = true): string {
  if (v == null) return "–";
  if (h.kind === "duration") return fmtMinutes(v);
  if (h.kind === "check") return v ? "done" : "not done";
  if (h.kind === "scale") return `${NUM1.format(v)}/${h.scale_max}`;
  return NUM.format(v) + (unit && h.unit ? ` ${h.unit}` : "");
}

/** The axis unit a habit's values use. */
export const unitOf = (k: Kind) => (k === "duration" ? "minutes" : "number") as "minutes" | "number";

/** '45', '45m', '1h30', '1h 30m', '1.5h', '1:30' -> minutes (null if unreadable). */
export function parseDuration(text: string): number | null {
  const s = text.trim().toLowerCase();
  if (!s) return null;
  let m = s.match(/^(\d+):(\d{1,2})$/);
  if (m) return +m[1] * 60 + +m[2];
  if (/^\d+(\.\d+)?$/.test(s)) return +s;
  m = s.match(/^(\d+)\s*h(?:ours?|rs?)?\s*(\d{1,2})$/);
  if (m) return +m[1] * 60 + +m[2];
  m = s.match(/^(?:(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?)?\s*(?:(\d+(?:\.\d+)?)\s*m(?:in(?:ute)?s?)?)?$/);
  if (m && (m[1] || m[2])) return (m[1] ? +m[1] * 60 : 0) + (m[2] ? +m[2] : 0);
  return null;
}

/** A typed value in the habit's terms, or null. */
export function parseInput(h: Pick<Habit, "kind">, text: string): number | null {
  if (h.kind === "duration") return parseDuration(text);
  const n = Number(text.replace(/,(?=\d{3}\b)/g, "").replace(",", ".").replace(/[^\d.-]/g, ""));
  return text.trim() && Number.isFinite(n) ? n : null;
}

// -- dates (local calendar dates as YYYY-MM-DD) ------------------------------------------------
export const isoDate = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const parseIso = (s: string) => new Date(s + "T00:00:00");

export function addDays(s: string, n: number): string {
  const d = parseIso(s);
  d.setDate(d.getDate() + n);
  return isoDate(d);
}

export function dayWords(s: string, today: string): string {
  if (s === today) return "Today";
  if (s === addDays(today, -1)) return "Yesterday";
  const d = parseIso(s);
  const diff = (parseIso(today).getTime() - d.getTime()) / 86400000;
  return d.toLocaleDateString("en-GB", diff < 7 ? { weekday: "long", day: "numeric", month: "short" } : { weekday: "short", day: "numeric", month: "short", year: "numeric" });
}

export const shortDate = (s: string) => parseIso(s).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
export const longDate = (s: string) => parseIso(s).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });

export function timeAgo(isoStamp: string): string {
  const s = (Date.now() - new Date(isoStamp).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(isoStamp).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
