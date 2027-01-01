import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, createApi, type Api } from "../src/api";
import { slot } from "../src/charts/colors";
import { addDays, dayWords, fmtClock, fmtValue, isoDate, parseClock, parseInput, plural } from "../src/format";
import type { Card, ProgressData, Review, Routine, TodayData } from "../src/types";
import { StateDots } from "../src/ui";
import * as outbox from "./outbox";

const KEY = "momentum.phone.key";
const CACHE = "momentum.phone.today."; // + date: the last answer for that day, shown when offline
const CACHE_DAYS = 14;
const POLL_MS = 15000;
const TIMEOUT_MS = 8000;

type Tab = "today" | "progress" | "more";
type Link = "ok" | "offline" | "key";
type OpBody = outbox.Op extends infer O ? (O extends outbox.Op ? Omit<O, "id" | "date"> : never) : never;

export function PhoneApp() {
  const [key, setKey] = useState(() => localStorage.getItem(KEY) ?? "");
  const signOut = () => {
    // forget the key and the cached habits; anything still waiting to be sent is kept
    Object.keys(localStorage)
      .filter((k) => k === KEY || k.startsWith(CACHE))
      .forEach((k) => localStorage.removeItem(k));
    setKey("");
  };
  if (!key) return <Connect onKey={(k) => (localStorage.setItem(KEY, k), setKey(k))} />;
  return <Signed key={key} token={key} signOut={signOut} />;
}

function Connect({ onKey }: { onKey: (key: string) => void }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const k = text.trim();
    if (!/^[A-Za-z0-9_-]{16,128}$/.test(k)) return setError("That doesn't look like a key.");
    setBusy(true);
    createApi("", k, TIMEOUT_MS)
      .status()
      .then(
        () => onKey(k),
        (e) => setError(e instanceof ApiError && e.status === 401 ? "The laptop says that key is wrong." : "Can't reach the laptop."),
      )
      .finally(() => setBusy(false));
  };
  return (
    <main className="ph-main">
      <h1>Connect to your Momentum</h1>
      <p className="mom-muted">
        On the laptop run <code>uv run momentum-phone link</code> and paste the key it shows.
      </p>
      <form className="mom-card ph-stack" onSubmit={submit}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Key" aria-label="Key" autoCapitalize="off" autoCorrect="off" spellCheck={false} />
        <button type="submit" className="mom-primary" disabled={busy || !text.trim()}>
          Connect
        </button>
        {error && <p className="mom-danger-text">{error}</p>}
      </form>
    </main>
  );
}

const readCache = (day: string): TodayData | null => {
  try {
    return JSON.parse(localStorage.getItem(CACHE + day) ?? "null");
  } catch {
    return null;
  }
};

function writeCache(data: TodayData) {
  localStorage.setItem(CACHE + data.date, JSON.stringify(data));
  Object.keys(localStorage)
    .filter((k) => k.startsWith(CACHE))
    .sort()
    .slice(0, -CACHE_DAYS)
    .forEach((k) => localStorage.removeItem(k));
}

/** A day never loaded, while offline: the latest known habits with nothing filled in. */
function blankDay(day: string): TodayData | null {
  const latest = Object.keys(localStorage)
    .filter((k) => k.startsWith(CACHE))
    .sort()
    .pop();
  const from = latest ? readCache(latest.slice(CACHE.length)) : null;
  if (!from) return null;
  const habits = from.habits.map((c): Card => ({ ...c, date: day, day_value: null, due: true, period: null, progress_words: "", how_well: "", recent: [], entries: [], away: null }));
  return { date: day, today: day, habits, due: 0, done: 0, partial: 0 };
}

function send(api: Api) {
  return async (op: outbox.Op) => {
    if (op.kind === "log") await api.log(op.habitId, op.value, { date: op.date, mode: op.mode, note: op.note, client_id: op.id });
    else if (op.kind === "routine") await api.logRoutine(op.routineId, op.date, op.id);
    else {
      const r = await api.quick(op.text, { date: op.date, client_id: op.id });
      if (r.problems.length) throw new ApiError(r.problems.join("; "), 422);
      if (!r.items.length) throw new ApiError("nothing to log in that", 422);
    }
  };
}

function Signed({ token, signOut }: { token: string; signOut: () => void }) {
  const api = useMemo(() => createApi("", token, TIMEOUT_MS), [token]);
  const [tab, setTab] = useState<Tab>("today");
  const [picked, setPicked] = useState(""); // "" = today, whatever the date becomes
  const [serverToday, setServerToday] = useState("");
  const [link, setLink] = useState<Link>("ok");
  const [box, setBox] = useState(() => outbox.load(localStorage));
  const [data, setData] = useState<TodayData | null>(null);
  const [routines, setRoutines] = useState<Routine[]>([]);
  const [review, setReview] = useState<Review | null>(null);
  const deviceToday = isoDate(new Date());
  // The phone's date can run ahead of a stale answer (offline overnight), so take the later one.
  const today = serverToday > deviceToday ? serverToday : deviceToday;
  const day = picked || today;
  const dayRef = useRef(day);
  dayRef.current = day;
  const sending = useRef<Promise<void> | null>(null);

  const problem = useCallback((e: unknown) => setLink(e instanceof ApiError && e.status === 401 ? "key" : "offline"), []);

  /** Send what's waiting, then fetch the day shown. */
  const sync = useCallback(async () => {
    // one flush at a time; a sync that arrives meanwhile waits for it, so it doesn't fetch a half-sent day
    sending.current ??= outbox.flush(localStorage, send(api)).then(() => {
      sending.current = null;
      setBox(outbox.load(localStorage));
    });
    await sending.current;
    const want = dayRef.current;
    try {
      const status = await api.status();
      setServerToday(status.today);
      const on = want > status.today ? status.today : want;
      const fresh = await api.today(on);
      writeCache(fresh);
      if (dayRef.current === want) setData(fresh);
      setLink("ok");
      api.routines(on).then((r) => setRoutines(r.routines), problem);
      api.review().then(setReview, problem);
    } catch (e) {
      problem(e);
    }
  }, [api, problem]);

  useEffect(() => {
    setData(readCache(day) ?? blankDay(day));
    void sync();
  }, [day, sync]);

  useEffect(() => {
    const wake = () => document.visibilityState === "visible" && void sync();
    const t = window.setInterval(wake, POLL_MS);
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("online", wake);
    return () => {
      window.clearInterval(t);
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("online", wake);
    };
  }, [sync]);

  const add = (op: OpBody) => {
    outbox.enqueue(localStorage, { ...op, id: outbox.newId(), date: day } as outbox.Op);
    setBox(outbox.load(localStorage));
    void sync();
  };

  const edit = (change: () => void) => {
    change();
    setBox(outbox.load(localStorage));
    void sync();
  };

  const shown = data?.date === day ? data : null;

  return (
    <>
      <main className="ph-main">
        {link === "offline" && (
          <div className="mom-banner mom-banner-demo" role="status">
            Laptop not reachable. What you log is kept here and sent when it's back.
          </div>
        )}
        {link === "key" && (
          <div className="mom-banner mom-banner-error">
            The laptop no longer accepts this key.{" "}
            <button className="mom-link" onClick={signOut}>
              Enter the new one
            </button>
          </div>
        )}
        {box.failed.length > 0 && (
          <div className="mom-banner mom-banner-error ph-stack">
            <strong>Not logged:</strong>
            {box.failed.map((f) => (
              <div key={f.id}>
                {f.label} ({dayWords(f.date, today)}): {f.error}
                <div className="mom-row">
                  <button onClick={() => edit(() => outbox.retry(localStorage, f.id))}>Try again</button>
                  <button onClick={() => edit(() => outbox.discard(localStorage, f.id))}>Discard</button>
                </div>
              </div>
            ))}
          </div>
        )}

        {tab === "today" && (
          <>
            <header className="ph-day">
              <button onClick={() => setPicked(addDays(day, -1))} aria-label="Previous day">
                ‹
              </button>
              <div>
                <h1>{dayWords(day, today)}</h1>
                <p className="mom-muted mom-small">{shown?.due ? `${shown.done} of ${plural(shown.due, "daily target")} met${shown.partial ? `, ${shown.partial} partly` : ""}` : " "}</p>
              </div>
              <button onClick={() => setPicked(addDays(day, 1) >= today ? "" : addDays(day, 1))} disabled={day >= today} aria-label="Next day">
                ›
              </button>
            </header>

            <QuickBox onAdd={(text) => add({ kind: "quick", text, label: `"${text}"` })} waiting={box.queue.filter((o) => o.kind === "quick")} />

            {review?.due && review.gaps.length > 0 && (
              <section className="mom-card ph-stack">
                <strong>End of week: some days weren't logged</strong>
                {review.gaps.map((g) => (
                  <div key={g.habit.id} className="mom-row">
                    <span>{g.habit.name}</span>
                    {g.days.map((d) => (
                      <button key={d} className="mom-chip" onClick={() => setPicked(d === today ? "" : d)}>
                        {dayWords(d, today)}
                      </button>
                    ))}
                  </div>
                ))}
              </section>
            )}

            {routines.length > 0 && (
              <div className="mom-row">
                {routines.map((r) => {
                  const waiting = box.queue.some((o) => o.kind === "routine" && o.routineId === r.id && o.date === day);
                  const done = waiting || (r.done && shown != null);
                  return (
                    <button key={r.id} className={done ? "mom-check on" : "mom-check"} disabled={done} onClick={() => add({ kind: "routine", routineId: r.id, label: r.name })}>
                      {done ? "✓ " : ""}
                      {r.name}
                    </button>
                  );
                })}
              </div>
            )}

            {!shown && <p className="mom-muted">{link === "ok" ? "Loading…" : "Nothing saved on this phone yet."}</p>}
            {shown && shown.habits.length === 0 && <p className="mom-muted">No habits yet. Add them in Momentum on the laptop.</p>}
            {shown?.habits.map((c) => (
              <HabitCard
                key={`${day}:${c.habit.id}`}
                card={c}
                queue={box.queue}
                day={day}
                onLog={(value, mode, label) => add({ kind: "log", habitId: c.habit.id, value, mode, label })}
                onDelete={(id) => api.deleteEntry(id).then(sync, problem)}
              />
            ))}
          </>
        )}

        {tab === "progress" && <Progress api={api} today={today} problem={problem} />}

        {tab === "more" && (
          <>
            <h1>This phone</h1>
            <section className="mom-card ph-stack">
              <p>
                {link === "ok" ? "Connected to your laptop." : "Not connected at the moment."} {box.queue.length ? `${plural(box.queue.length, "item")} waiting to send.` : "Nothing waiting to send."}
              </p>
              {box.queue.map((o) => (
                <div key={o.id} className="mom-row">
                  <span>
                    {o.label} <span className="mom-muted">({dayWords(o.date, today)})</span>
                  </span>
                  <button className="mom-push" onClick={() => edit(() => outbox.discard(localStorage, o.id))}>
                    Discard
                  </button>
                </div>
              ))}
              <button onClick={() => void sync()}>Send and refresh now</button>
            </section>
            <AddToHome token={token} />
            <section className="mom-card ph-stack">
              <p className="mom-muted">Adding or changing habits, breaks and routines is done on the laptop.</p>
              <button onClick={signOut}>Disconnect this phone</button>
            </section>
          </>
        )}
      </main>
      <nav className="ph-tabs" aria-label="Momentum">
        {(["today", "progress", "more"] as const).map((t) => (
          <button key={t} className={tab === t ? "on" : ""} aria-current={tab === t ? "page" : undefined} onClick={() => setTab(t)}>
            {t === "today" ? "Today" : t === "progress" ? "Progress" : box.queue.length ? `More (${box.queue.length})` : "More"}
          </button>
        ))}
      </nav>
    </>
  );
}

/** Home-screen apps on iPhone don't share Safari's storage, so the key has to be carried over once. */
function AddToHome({ token }: { token: string }) {
  const [copied, setCopied] = useState(false);
  const standalone = window.matchMedia("(display-mode: standalone)").matches;
  if (standalone) return null;
  return (
    <section className="mom-card ph-stack">
      <strong>Put Momentum on your home screen</strong>
      <p className="mom-muted">
        Copy the key, tap Share then "Add to Home Screen", open the new icon and paste the key.
      </p>
      {navigator.clipboard ? (
        <button onClick={() => navigator.clipboard.writeText(token).then(() => setCopied(true), () => undefined)}>{copied ? "Copied" : "Copy key"}</button>
      ) : (
        <code className="ph-key">{token}</code>
      )}
    </section>
  );
}

/** Type or dictate (the microphone key on the phone's keyboard): "3 water, gym, bed 23:40". */
function QuickBox({ onAdd, waiting }: { onAdd: (text: string) => void; waiting: outbox.Op[] }) {
  const [text, setText] = useState("");
  return (
    <form
      className="mom-card ph-stack ph-quick"
      onSubmit={(e) => {
        e.preventDefault();
        if (!text.trim()) return;
        onAdd(text.trim());
        setText("");
      }}
    >
      <textarea rows={2} value={text} maxLength={500} onChange={(e) => setText(e.target.value)} placeholder="Say or type what you did: 3 water, gym, bed 23:40" aria-label="What you did" />
      <button type="submit" className="mom-primary" disabled={!text.trim()}>
        Log
      </button>
      {waiting.length > 0 && <p className="mom-muted mom-small">Waiting to send: {waiting.map((w) => w.label).join(", ")}</p>}
    </form>
  );
}

function HabitCard({
  card,
  queue,
  day,
  onLog,
  onDelete,
}: {
  card: Card;
  queue: outbox.Op[];
  day: string;
  onLog: (value: number, mode: "add" | "set", label: string) => void;
  onDelete: (entryId: number) => void;
}) {
  const h = card.habit;
  const color = slot(h.color);
  const value = outbox.withPending(card.day_value, queue, h.id, day, h.kind);
  const waiting = queue.some((o) => o.kind === "log" && o.habitId === h.id && o.date === day);
  const avoid = h.kind === "check" && h.goal === "at_most" && h.period === "day" && !h.target;
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const on = (v: boolean) => (v ? { background: color, borderColor: color } : undefined);
  const add = (v: number) => onLog(v, "add", `${h.name} +${fmtValue(h, v)}`);
  const set = (v: number) => onLog(v, "set", `${h.name} = ${h.kind === "check" ? (v ? "done" : "not done") : fmtValue(h, v)}`);

  const parsed = parseInput(h, text);
  const typedOk = parsed != null && parsed >= 0 && (h.kind !== "count" || Number.isInteger(parsed));
  const typed = (label: string, submit: (v: number) => void) => (
    <form
      className="ph-row"
      onSubmit={(e) => {
        e.preventDefault();
        if (!typedOk) return;
        submit(parsed!);
        setText("");
      }}
    >
      <input value={text} onChange={(e) => setText(e.target.value)} inputMode={h.kind === "duration" ? "text" : "decimal"} placeholder={h.kind === "duration" ? "e.g. 30m" : h.unit || "amount"} aria-label={`${h.name}: amount`} />
      <button type="submit" disabled={!typedOk}>
        {label}
      </button>
    </form>
  );

  let control;
  if (avoid) {
    const slipped = (value ?? 0) > 0;
    control = <button className="mom-check" onClick={() => set(slipped ? 0 : 1)}>{slipped ? "✗ Slipped · undo" : "Log a slip"}</button>;
  } else if (h.kind === "check") {
    const done = (value ?? 0) > 0;
    control = (
      <button className={`mom-check ${done ? "on" : ""}`} style={on(done)} aria-pressed={done} onClick={() => set(done ? 0 : 1)}>
        {done ? "✓ Done" : "Mark done"}
      </button>
    );
  } else if (h.kind === "count") {
    const n = value ?? 0;
    control = (
      <div className="ph-stepper">
        <button disabled={n <= 0} onClick={() => set(Math.max(0, n - 1))} aria-label={`One less ${h.unit || h.name}`}>
          −
        </button>
        <span className="num">{n}</span>
        <button onClick={() => add(1)} aria-label={`One more ${h.unit || h.name}`}>
          +
        </button>
      </div>
    );
  } else if (h.kind === "scale" && h.scale_max <= 10) {
    control = (
      <div className="ph-scale" role="radiogroup" aria-label={`${h.name} rating`}>
        {Array.from({ length: h.scale_max }, (_, i) => i + 1).map((n) => {
          const is = value != null && Math.round(value) === n;
          return (
            <button key={n} role="radio" aria-checked={is} className={is ? "on" : ""} style={on(is)} onClick={() => set(is ? 0 : n)}>
              {n}
            </button>
          );
        })}
      </div>
    );
  } else if (h.kind === "scale") {
    control = typed("Set", set);
  } else if (h.kind === "time") {
    control = <TimeControl key={String(value)} name={h.name} value={value} onSet={set} />;
  } else {
    control = typed("Add", add);
  }

  return (
    <article className={`mom-card ph-habit ${card.due ? "" : "mom-rest"}`} style={{ borderLeftColor: color }}>
      <div className="ph-head">
        <strong>{h.name}</strong>
        <span className="mom-muted mom-small">{card.target_words}</span>
      </div>
      {h.caveat && <div className="mom-muted mom-small">Caveat: {h.caveat}</div>}
      <div className="mom-small">
        {/* the words and state come from the laptop; until it has the new items, say so instead */}
        {waiting ? (
          <span className="mom-muted">waiting to send</span>
        ) : (
          <span className={card.period?.state === "met" ? "mom-met-text" : undefined}>
            {card.period?.state === "met" && "✓ "}
            {card.period?.state === "partial" && "~ "}
            {card.progress_words}
          </span>
        )}
        {card.streak > 0 && card.since_slip == null && (
          <span className="mom-muted">
            {" "}
            · {card.streak}-{card.streak_unit} streak
          </span>
        )}
        {card.away && <span className="mom-muted"> · away: {card.away}</span>}
      </div>
      {control}
      {card.entries.length > 0 && (
        <button className="mom-link ph-entries" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {card.entries.length} {card.entries.length === 1 ? "entry" : "entries"} {open ? "▴" : "▾"}
        </button>
      )}
      {open &&
        card.entries.map((e) => (
          <div key={e.id} className="mom-row">
            <span className="num">{h.kind === "check" ? "done" : fmtValue(h, e.value)}</span>
            <span className="mom-muted mom-small">{e.note}</span>
            <button className="mom-push" onClick={() => onDelete(e.id)}>
              Delete
            </button>
          </div>
        ))}
    </article>
  );
}

function TimeControl({ name, value, onSet }: { name: string; value: number | null; onSet: (v: number) => void }) {
  const current = value != null ? fmtClock(value) : "";
  const [text, setText] = useState(current);
  const v = parseClock(text);
  return (
    <form
      className="ph-row"
      onSubmit={(e) => {
        e.preventDefault();
        if (v != null) onSet(v);
      }}
    >
      <input type="time" value={text} onChange={(e) => setText(e.target.value)} aria-label={`${name}: time`} />
      <button type="submit" disabled={v == null || text === current}>
        {current ? "Change" : "Set"}
      </button>
    </form>
  );
}

function Progress({ api, today, problem }: { api: Api; today: string; problem: (e: unknown) => void }) {
  const [data, setData] = useState<ProgressData | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    api.progress(addDays(today, -29)).then(setData, (e) => (setFailed(true), problem(e)));
  }, [api, today, problem]);
  return (
    <>
      <h1>Last 30 days</h1>
      {!data && <p className="mom-muted">{failed ? "Progress needs the laptop to be reachable." : "Loading…"}</p>}
      {data && (
        <section className="mom-card">
          <div className="ph-big num">{data.consistency.pct == null ? "–" : `${Math.round(data.consistency.pct)}%`}</div>
          <p className="mom-muted mom-small">of targets met, all habits</p>
        </section>
      )}
      {data?.habits.map((r) => (
        <article key={r.habit.id} className="mom-card ph-habit" style={{ borderLeftColor: slot(r.habit.color) }}>
          <div className="ph-head">
            <strong>{r.habit.name}</strong>
            <span className="num">{r.consistency.pct == null ? "–" : `${Math.round(r.consistency.pct)}%`}</span>
          </div>
          <div className="mom-muted mom-small">
            {r.since_slip != null ? `clean for ${plural(r.since_slip, "day")}` : `${r.streak}-${r.streak_unit} streak · best ${r.best_streak}`}
          </div>
          <StateDots recent={r.recent} color={slot(r.habit.color)} />
        </article>
      ))}
    </>
  );
}
