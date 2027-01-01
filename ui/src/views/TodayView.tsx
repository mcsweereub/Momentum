import { useEffect, useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { slot, tint } from "../charts";
import { addDays, dayWords, fmtClock, fmtValue, parseClock, parseInput, plural, shortDate } from "../format";
import type { Card, QuickResult } from "../types";
import { ErrorNote, PageHead, SourceBadge, StateDots } from "../ui";

export function TodayView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [day, setDay] = useState<string>("");
  const on = day || shell.today;
  const { data, error, loading } = useLoad(() => api.today(on), [on, shell.version]);
  const [err, setErr] = useState<string | null>(null);
  const isToday = on === shell.today;

  const groups = new Map<string, Card[]>();
  for (const c of data?.habits ?? []) {
    const g = c.habit.category || "Other";
    groups.set(g, [...(groups.get(g) ?? []), c]);
  }

  return (
    <div className={loading && data ? "is-loading" : ""}>
      <PageHead
        title={dayWords(on, shell.today)}
        sub={
          data
            ? data.due
              ? `${data.done} of ${plural(data.due, "daily target")} met${data.partial ? `, ${data.partial} partly` : ""}${isToday ? " so far" : ""}`
              : "Nothing due on this day"
            : " "
        }
      >
        <div className="mom-daynav">
          <button onClick={() => setDay(addDays(on, -1))} aria-label="Previous day">
            ‹
          </button>
          <input type="date" value={on} max={shell.today} onChange={(e) => e.target.value && setDay(e.target.value)} aria-label="Day" />
          <button onClick={() => setDay(addDays(on, 1))} disabled={isToday} aria-label="Next day">
            ›
          </button>
          {!isToday && <button onClick={() => setDay("")}>Today</button>}
        </div>
      </PageHead>
      <ErrorNote error={error ?? err} />
      <WeekReview shell={shell} onPick={setDay} />
      <QuickLog shell={shell} day={on} />
      <Routines shell={shell} day={on} onError={setErr} />
      {data && data.due > 0 && (
        <div className="mom-day-meter" aria-hidden>
          <div style={{ width: `${(100 * (data.done + data.partial / 2)) / data.due}%` }} />
        </div>
      )}
      {[...groups].map(([g, cards]) => (
        <section key={g} className="mom-group">
          <h2 className="mom-group-title">{g}</h2>
          <div className="mom-habit-list">
            {cards.map((c) => (
              <HabitRow key={c.habit.id} card={c} day={on} shell={shell} onError={setErr} />
            ))}
          </div>
        </section>
      ))}
      {isToday && <PreviousDays shell={shell} onError={setErr} />}
      <p className="mom-muted mom-small mom-mt">
        Tip: you can also tell Claude Code what you did ("log 3 glasses of water, a 5k run and mood 7"). See Settings &amp; Claude.
      </p>
    </div>
  );
}

const PAST_DAYS = 14;

/** Fix up earlier days without leaving Today: pick one of the last two weeks from the dropdown and
 *  its habits appear below, with the same controls as today's. */
function PreviousDays({ shell, onError }: { shell: Shell; onError: (e: string | null) => void }) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [day, setDay] = useState(() => addDays(shell.today, -1));
  const { data } = useLoad(() => (open ? api.today(day) : Promise.resolve(null)), [open, day, shell.version]);
  const days = Array.from({ length: PAST_DAYS }, (_, i) => addDays(shell.today, -(i + 1)));
  const cards = (data?.habits ?? []).filter((c) => c.due || c.entries.length);
  return (
    <details className="mom-card mom-previous mom-mt" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        <strong>Edit previous days</strong> <span className="mom-muted mom-small">change or fill in anything from the last two weeks</span>
      </summary>
      <div className="mom-row mom-mt">
        <label className="mom-inline">
          Day
          <select value={day} onChange={(e) => setDay(e.target.value)}>
            {days.map((d) => (
              <option key={d} value={d}>
                {dayWords(d, shell.today)}
              </option>
            ))}
          </select>
        </label>
        {data && (
          <span className="mom-muted mom-small">
            {data.due ? `${data.done} of ${plural(data.due, "daily target")} met${data.partial ? `, ${data.partial} partly` : ""}` : "nothing due that day"}
          </span>
        )}
      </div>
      {data && (
        <div className="mom-habit-list mom-mt">
          {cards.map((c) => (
            <HabitRow key={`${day}:${c.habit.id}`} card={c} day={day} shell={shell} onError={onError} />
          ))}
        </div>
      )}
    </details>
  );
}

function HabitRow({ card, day, shell, onError }: { card: Card; day: string; shell: Shell; onError: (e: string | null) => void }) {
  const api = useApi();
  const h = card.habit;
  const color = slot(h.color);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const p = card.period;
  const value = p?.value ?? null;
  const met = p?.state === "met";
  const partly = p?.state === "partial";
  const avoid = h.kind === "check" && h.goal === "at_most" && h.period === "day" && !h.target;
  const [tags, setTags] = useState("");
  const over = p?.state === "missed" && (h.goal === "at_most" || h.kind === "time");

  const send = (v: number | null, mode: "add" | "set" = "add") => {
    setBusy(true);
    onError(null);
    api
      .log(h.id, v, { date: day, mode, note: note || undefined, tags: tags.split(",").map((t) => t.trim()).filter(Boolean) })
      .then(() => {
        setText("");
        setNote("");
        setTags("");
        shell.changed();
      }, (e) => onError(`${h.name}: ${e.message}`))
      .finally(() => setBusy(false));
  };
  const remove = (id: number) => api.deleteEntry(id).then(shell.changed, (e) => onError(e.message));

  const dv = card.day_value ?? 0;
  const pct = h.target ? Math.min(100, ((value ?? 0) / h.target) * 100) : value ? 100 : 0;

  // filled from the food or workout log: logging happens there, not with a number here
  const from = h.derive?.type === "food" ? "food" : h.derive?.type === "cardio" ? "training" : null;

  let control;
  if (from) {
    control = <button onClick={() => shell.go(from)}>{from === "food" ? "Log food" : "Log cardio"}</button>;
  } else if (avoid) {
    const slipped = dv > 0;
    control = slipped ? (
      <button className="mom-check" disabled={busy} onClick={() => send(0, "set")} title="Take the slip back">
        ✗ Slipped · undo
      </button>
    ) : (
      <button className="mom-check" disabled={busy} onClick={() => send(1)}>
        Log a slip
      </button>
    );
  } else if (h.kind === "check") {
    const done = dv > 0;
    control = (
      <button className={`mom-check ${done ? "on" : ""}`} style={done ? { background: color, borderColor: color } : undefined} disabled={busy} onClick={() => send(done ? 0 : 1, "set")} aria-pressed={done}>
        {done ? "✓ Done" : "Mark done"}
      </button>
    );
  } else if (h.kind === "count") {
    control = (
      <div className="mom-stepper">
        <button disabled={busy || dv <= 0} onClick={() => send(Math.max(0, dv - 1), "set")} aria-label={`One less ${h.unit || h.name}`}>
          −
        </button>
        <span className="mom-stepper-value">{dv}</span>
        <button disabled={busy} onClick={() => send(1)} aria-label={`One more ${h.unit || h.name}`}>
          +
        </button>
        <AddBox h={card} text={text} setText={setText} busy={busy} onAdd={(v) => send(v)} />
      </div>
    );
  } else if (h.kind === "scale") {
    const current = card.day_value;
    control =
      h.scale_max <= 10 ? (
        <div className="mom-scale" role="radiogroup" aria-label={`${h.name} rating`}>
          {Array.from({ length: h.scale_max }, (_, i) => i + 1).map((n) => {
            const on = current != null && Math.round(current) === n;
            return (
              <button key={n} role="radio" aria-checked={on} className={on ? "on" : ""} style={on ? { background: color, borderColor: color } : undefined} disabled={busy} onClick={() => send(on ? 0 : n, "set")}>
                {n}
              </button>
            );
          })}
        </div>
      ) : (
        <AddBox h={card} text={text} setText={setText} busy={busy} label="Set" onAdd={(v) => send(v, "set")} />
      );
  } else if (h.kind === "time") {
    control = <TimeBox key={`${day}:${card.day_value}`} h={card} busy={busy} onSet={(v) => send(v, "set")} />;
  } else {
    control = <AddBox h={card} text={text} setText={setText} busy={busy} onAdd={(v) => send(v)} />;
  }

  return (
    <article className={`mom-card mom-habit ${!card.due ? "mom-rest" : ""}`} style={{ borderLeftColor: color }}>
      <div className="mom-habit-main">
        <div className="mom-habit-head">
          <button className="mom-link-plain mom-habit-name" onClick={() => shell.go("habit", h.id)}>
            {h.name}
          </button>
          <span className="mom-muted mom-small">{card.target_words}</span>
          {!card.due && <span className="mom-badge">day off</span>}
          {card.away && <span className="mom-badge">away: {card.away}</span>}
        </div>
        {h.caveat && <div className="mom-muted mom-small mom-caveat">Caveat: {h.caveat}</div>}
        <div className="mom-habit-progress">
          <span className={over ? "mom-danger-text" : met ? "mom-met-text" : undefined}>
            {met && "✓ "}
            {partly && "~ "}
            {over && "✗ "}
            {day === shell.today ? card.progress_words : card.progress_words.replace(/ today$/, " that day")}
          </span>
          {card.how_well && (h.kind === "time" || h.partial != null) && (
            <span className="mom-muted mom-small">
              {partly ? "partly met: " : ""}
              {card.how_well}
            </span>
          )}
          {h.goal !== "none" && h.target != null && h.kind !== "scale" && h.kind !== "time" && !(h.kind === "check" && h.period === "day") && (
            <div className={`mom-meter ${over ? "over" : ""}`} aria-hidden>
              <div style={{ width: `${pct}%`, background: over ? undefined : partly ? tint(color) : color }} />
            </div>
          )}
        </div>
        <div className="mom-habit-meta">
          <StateDots recent={card.recent} color={color} />
          {card.since_slip != null && <span className="mom-streak">clean for {plural(card.since_slip, "day")}</span>}
          {card.since_slip == null && card.streak > 0 && (
            <span className="mom-streak" title={`best: ${card.best_streak}`}>
              {card.streak}-{card.streak_unit} streak
            </span>
          )}
          {card.entries.length > 0 && (
            <button className="mom-link mom-small" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
              {card.entries.length} {card.entries.length === 1 ? "entry" : "entries"}
              {open ? " ▴" : " ▾"}
            </button>
          )}
          {card.entries.length === 0 && (
            <button className="mom-link mom-small" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
              add a note
            </button>
          )}
        </div>
        {open && (
          <div className="mom-entries">
            {card.entries.map((e) => (
              <div key={e.id} className="mom-entry">
                <span className="num">{h.kind === "check" ? "done" : fmtValue(h, e.value)}</span>
                <SourceBadge source={e.source} />
                <span className="mom-muted mom-entry-note">
                  {e.note}
                  {e.tags?.length ? ` #${e.tags.join(" #")}` : ""}
                  {e.auto ? " (filled in)" : ""}
                </span>
                <button className="mom-quiet mom-small" onClick={() => remove(e.id)} aria-label="Delete entry">
                  ✕
                </button>
              </div>
            ))}
            <input className="mom-note" placeholder="Note for the next entry (optional)" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
            <input className="mom-note" placeholder="Tags, comma separated: travel, ill (optional)" value={tags} maxLength={120} onChange={(e) => setTags(e.target.value)} />
          </div>
        )}
      </div>
      <div className="mom-habit-control">{control}</div>
    </article>
  );
}

function AddBox({ h, text, setText, busy, onAdd, label = "Add" }: { h: Card; text: string; setText: (s: string) => void; busy: boolean; onAdd: (v: number) => void; label?: string }) {
  const habit = h.habit;
  const v = parseInput(habit, text);
  const ok = v != null && v >= 0 && (habit.kind !== "count" || Number.isInteger(v));
  const placeholder = habit.kind === "duration" ? "e.g. 30m" : habit.kind === "scale" ? `1–${habit.scale_max}` : habit.unit || "amount";
  return (
    <form
      className="mom-addbox"
      onSubmit={(e) => {
        e.preventDefault();
        if (ok) onAdd(v!);
      }}
    >
      <input value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} aria-label={`${habit.name}: amount to ${label.toLowerCase()}`} inputMode={habit.kind === "duration" ? "text" : "decimal"} />
      <button type="submit" disabled={busy || !ok}>
        {label}
      </button>
    </form>
  );
}

/** A time of day: one per day, so setting it again replaces it (clear it by deleting the entry). */
function TimeBox({ h, busy, onSet }: { h: Card; busy: boolean; onSet: (v: number) => void }) {
  const habit = h.habit;
  const current = h.day_value != null ? fmtClock(h.day_value) : "";
  const [text, setText] = useState(current);
  const v = parseClock(text);
  return (
    <form
      className="mom-addbox"
      onSubmit={(e) => {
        e.preventDefault();
        if (v != null) onSet(v);
      }}
    >
      <input type="time" value={text} onChange={(e) => setText(e.target.value)} aria-label={`${habit.name}: time`} />
      <button type="submit" disabled={busy || v == null || text === current}>
        {current ? "Change" : "Set"}
      </button>
    </form>
  );
}

/** The end-of-week review: due days with nothing logged, shown on the week's last day and the first
 *  few days of the next. Each day opens that day here; "Done" puts it away for the week. */
function WeekReview({ shell, onPick }: { shell: Shell; onPick: (day: string) => void }) {
  const api = useApi();
  const { data } = useLoad(() => api.review(), [shell.version, shell.today]);
  if (!data?.due) return null;
  return (
    <section className="mom-card mom-review" aria-label="End of week review">
      <h2>End of week: a few days weren't logged</h2>
      <p className="mom-muted mom-small">
        Week of {shortDate(data.week_start)}. Pick a day to fill it in, or add a break if you were away.
      </p>
      <ul>
        {data.gaps.map((g) => (
          <li key={g.habit.id} className="mom-row">
            <strong>{g.habit.name}</strong>
            {g.week ? (
              <span className="mom-muted">nothing logged all week</span>
            ) : (
              <span className="mom-chips">
                {g.days.map((d) => (
                  <button key={d} className="mom-chip" onClick={() => onPick(d)}>
                    {new Date(d + "T00:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric" })}
                  </button>
                ))}
              </span>
            )}
          </li>
        ))}
      </ul>
      <div className="mom-row">
        <button onClick={() => api.saveSettings({ review_dismissed: data.week_start }).then(shell.changed)}>Done for this week</button>
        <button className="mom-link" onClick={() => shell.go("plan")}>
          Add a break
        </button>
      </div>
    </section>
  );
}

/** Type what you did: "3 water, gym, bed 23:40". Shows what each piece will log before you press Log. */
function QuickLog({ shell, day }: { shell: Shell; day: string }) {
  const api = useApi();
  const [text, setText] = useState("");
  const [preview, setPreview] = useState<QuickResult | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!text.trim()) {
      setPreview(null);
      return;
    }
    const t = window.setTimeout(() => api.quick(text, { date: day, dry_run: true }).then(setPreview, () => setPreview(null)), 350);
    return () => window.clearTimeout(t);
  }, [text, day, api]);
  const ok = !!preview && preview.items.length > 0 && preview.problems.length === 0;
  const submit = () => {
    setBusy(true);
    api
      .quick(text, { date: day })
      .then((r) => {
        if (r.problems.length) return setPreview(r);
        setDone(r.logged.map((l) => `${l.habit}${l.value && l.value !== "done" ? ` ${l.value}` : ""}`).join(", "));
        setText("");
        shell.changed();
      }, (e) => setPreview({ items: [], problems: [e.message], logged: [] }))
      .finally(() => setBusy(false));
  };
  return (
    <section className="mom-card">
      <form
        className="mom-quick"
        onSubmit={(e) => {
          e.preventDefault();
          if (ok) submit();
        }}
      >
        <input value={text} onChange={(e) => (setText(e.target.value), setDone(null))} placeholder='Type what you did: "3 water, gym, bed 23:40, meditated 10 min"' aria-label="Log by typing" maxLength={500} />
        <button type="submit" className="mom-primary" disabled={!ok || busy}>
          Log
        </button>
      </form>
      {preview && (
        <div className="mom-quick-preview mom-small">
          {preview.items.map((i, k) => (
            <span key={k} className="mom-badge">
              {i.habit}
              {i.value ? `: ${i.value}` : i.routine ? " (routine)" : ""}
            </span>
          ))}
          {preview.problems.map((p, k) => (
            <span key={`p${k}`} className="mom-danger-text">
              {p}
            </span>
          ))}
        </div>
      )}
      {done && <p className="mom-muted mom-small mom-mt">Logged: {done}.</p>}
    </section>
  );
}

function Routines({ shell, day, onError }: { shell: Shell; day: string; onError: (e: string | null) => void }) {
  const api = useApi();
  const { data } = useLoad(() => api.routines(day), [shell.version, day]);
  if (!data?.routines.length) return null;
  return (
    <div className="mom-routines">
      <span className="mom-muted mom-small">Routines</span>
      {data.routines.map((r) => (
        <button key={r.id} className={r.done ? "mom-check on" : "mom-check"} disabled={r.done} onClick={() => api.logRoutine(r.id, day).then(shell.changed, (e) => onError(e.message))}>
          {r.done ? "✓ " : ""}
          {r.name}
        </button>
      ))}
    </div>
  );
}
