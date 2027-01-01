// Words and numbers, matching the backend's habits.fmt_value so the app and the CLI say the same thing.
import { fmtClock, fmtMinutes } from "./charts/scale";
export { fmtClock };
import type { Habit, Kind } from "./types";

const NUM = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 2 });
const NUM1 = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

const NUM0 = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });

/** 1,986 (whole from 1,000), 152.4 (one place from 100), 72.45. Mirrors habits.fmt_number. */
export const fmtNumber = (v: number) => (Math.abs(v) >= 1000 ? NUM0 : Math.abs(v) >= 100 ? NUM1 : NUM).format(v);

export function fmtValue(h: Pick<Habit, "kind" | "unit" | "scale_max">, v: number | null | undefined, unit = true): string {
  if (v == null) return "–";
  if (h.kind === "duration") return fmtMinutes(v);
  if (h.kind === "check") return v ? "done" : "not done";
  if (h.kind === "scale") return `${NUM1.format(v)}/${h.scale_max}`;
  if (h.kind === "time") return fmtClock(v);
  return fmtNumber(v) + (unit && h.unit ? ` ${h.unit}` : "");
}

/** The axis unit a habit's values use. */
export const unitOf = (k: Kind) => (k === "duration" ? "minutes" : k === "time" ? "clock" : "number") as "minutes" | "number" | "clock";

/** "23:30", "2330", "11:30pm", "12am", "7" -> minutes after midnight (null if unreadable). Mirrors habits.parse_clock. */
export function parseClock(text: string): number | null {
  const s = text.trim().toLowerCase().replace(/\s+/g, "");
  const m = s.match(/^(\d{1,2})(?:[:.]?(\d{2}))?(am|pm)?$/);
  if (!m) return null;
  let h = +m[1];
  const min = m[2] ? +m[2] : 0;
  if (min > 59) return null;
  if (m[3]) {
    if (h < 1 || h > 12) return null;
    h = (h % 12) + (m[3] === "pm" ? 12 : 0);
  } else if (h === 24 && min === 0) h = 0;
  else if (h > 23) return null;
  return h * 60 + min;
}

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
  if (h.kind === "time") return parseClock(text);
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

/** Cardio time or pace from minutes: 5:30, 1:05:00. Mirrors training.fmt_time. */
export function fmtTime(minutes: number): string {
  const s = Math.round(minutes * 60);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** How far a value beat (+) or missed (−) the target, in words. Mirrors habits.margin_words. */
export function marginWords(h: Pick<Habit, "kind" | "unit" | "scale_max" | "goal" | "target">, m: number | null | undefined): string {
  if (m == null || h.target == null || h.goal === "none") return "";
  if (Math.abs(m) < 1e-9) return h.kind === "time" ? "right on time" : "right on target";
  const good = m > 0;
  const size = Math.abs(m) >= 10 ? Math.round(Math.abs(m)) : Math.round(Math.abs(m) * 10) / 10;
  if (!size) return h.kind === "time" ? "right on time" : "right on target";
  if (h.kind === "time") return `${fmtMinutes(size)} ${(h.goal === "at_most" ? good : !good) ? "early" : "late"}`;
  const amount =
    h.kind === "check" ? plural(size, "time") : h.kind === "scale" ? `${NUM1.format(size)} point${size === 1 ? "" : "s"}` : fmtValue(h, size);
  return h.goal === "at_most" ? `${amount} ${good ? "under" : "over"}` : `${amount} ${good ? "over" : "short"}`;
}
