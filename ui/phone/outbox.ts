// Everything logged on the phone goes into a queue first and is sent from there, so a tap made while
// the laptop is asleep or out of reach is kept. Each item carries an id the server remembers, so
// resending after a lost answer never logs twice. No React or browser globals here (node tests it).

export type Op = { id: string; date: string; label: string } & (
  | { kind: "log"; habitId: number; value: number; mode: "add" | "set"; note?: string }
  | { kind: "quick"; text: string }
  | { kind: "routine"; routineId: number }
);

export type Failed = Op & { error: string };

export interface Box {
  queue: Op[];
  failed: Failed[];
}

export interface Storage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

const KEY = "momentum.phone.outbox";

export function load(storage: Storage): Box {
  try {
    const v = JSON.parse(storage.getItem(KEY) ?? "null");
    if (v && Array.isArray(v.queue) && Array.isArray(v.failed)) return v;
  } catch {
    /* unreadable: start empty */
  }
  return { queue: [], failed: [] };
}

const save = (storage: Storage, box: Box) => storage.setItem(KEY, JSON.stringify(box));

export function enqueue(storage: Storage, op: Op): void {
  const box = load(storage);
  save(storage, { ...box, queue: [...box.queue, op] });
}

export function discard(storage: Storage, id: string): void {
  const box = load(storage);
  save(storage, { queue: box.queue.filter((o) => o.id !== id), failed: box.failed.filter((o) => o.id !== id) });
}

export function retry(storage: Storage, id: string): void {
  const box = load(storage);
  const found = box.failed.find((o) => o.id === id);
  if (!found) return;
  const { error: _error, ...op } = found;
  save(storage, { queue: [...box.queue, op as Op], failed: box.failed.filter((o) => o.id !== id) });
}

/** Resolves when the server has the item; rejects otherwise, with `status` if the server answered. */
export type Send = (op: Op) => Promise<void>;

export type FlushResult = { sent: number; stopped: "" | "offline" | "key" };

/** Send in the order tapped. No answer (or a server fault): stop and keep everything for later.
 *  Refused (a bad value, a habit since deleted): set it aside for the user and carry on. */
export async function flush(storage: Storage, send: Send): Promise<FlushResult> {
  let sent = 0;
  for (;;) {
    const op = load(storage).queue[0];
    if (!op) return { sent, stopped: "" };
    try {
      await send(op);
      sent++;
      discard(storage, op.id); // re-reads: taps made while sending are kept
    } catch (e) {
      const status = (e as { status?: number }).status;
      if (status === 401) return { sent, stopped: "key" };
      if (status === undefined || status >= 500 || status === 408 || status === 429) return { sent, stopped: "offline" };
      const box = load(storage);
      save(storage, { queue: box.queue.filter((o) => o.id !== op.id), failed: [...box.failed, { ...op, error: String((e as Error).message) }] });
    }
  }
}

/** A habit's value on a day once the waiting items are in: what the controls should show. */
export function withPending(value: number | null, queue: Op[], habitId: number, date: string, kind: string): number | null {
  let v = value;
  for (const o of queue) {
    if (o.kind !== "log" || o.habitId !== habitId || o.date !== date) continue;
    if (o.mode === "set" || kind === "time") v = o.value;
    else if (kind === "check") v = 1;
    else v = (v ?? 0) + o.value;
  }
  return v;
}

/** A random id. (crypto.randomUUID needs HTTPS; this also works over the home network.) */
export function newId(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}
