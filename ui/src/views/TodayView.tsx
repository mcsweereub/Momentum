import { useState } from "react";
import type { Shell } from "../App";
import { useApi, useLoad } from "../api";
import { slot, tint } from "../charts";
import { addDays, dayWords, fmtClock, fmtValue, parseClock, parseInput, plural } from "../format";
import type { Card } from "../types";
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
      <p className="mom-muted mom-small mom-mt">
        Tip: you can also tell Claude Code what you did ("log 3 glasses of water, a 5k run and mood 7"). See Settings &amp; Claude.
      </p>
    </div>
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
  const over = p?.state === "missed" && (h.goal === "at_most" || h.kind === "time");

  const send = (v: number | null, mode: "add" | "set" = "add") => {
    setBusy(true);
    onError(null);
    api
      .log(h.id, v, { date: day, mode, note: note || undefined })
      .then(() => {
        setText("");
        setNote("");
        shell.changed();
      }, (e) => onError(`${h.name}: ${e.message}`))
      .finally(() => setBusy(false));
  };
  const remove = (id: number) => api.deleteEntry(id).then(shell.changed, (e) => onError(e.message));

  const dv = card.day_value ?? 0;
  const pct = h.target ? Math.min(100, ((value ?? 0) / h.target) * 100) : value ? 100 : 0;

  let control;
  if (h.kind === "check") {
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
        </div>
        <div className="mom-habit-progress">
          <span className={over ? "mom-danger-text" : met ? "mom-met-text" : undefined}>
            {met && "✓ "}
            {partly && "~ "}
            {over && "✗ "}
            {card.progress_words}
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
          {card.streak > 0 && (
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
                <span className="mom-muted mom-entry-note">{e.note}</span>
                <button className="mom-quiet mom-small" onClick={() => remove(e.id)} aria-label="Delete entry">
                  ✕
                </button>
              </div>
            ))}
            <input className="mom-note" placeholder="Note for the next entry (optional)" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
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
