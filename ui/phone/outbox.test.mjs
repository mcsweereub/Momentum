// `npm test` (Node 22.18+ reads the TypeScript directly).
import assert from "node:assert/strict";
import test from "node:test";
import { discard, enqueue, flush, load, newId, retry, withPending } from "./outbox.ts";

const memory = () => {
  const m = new Map();
  return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) };
};
const op = (id, extra = {}) => ({ id, date: "2026-12-03", label: id, kind: "log", habitId: 1, value: 1, mode: "add", ...extra });
const fail = (status) => Object.assign(new Error(`status ${status}`), { status });

test("sends in order and empties the queue", async () => {
  const s = memory();
  ["a", "b"].forEach((i) => enqueue(s, op(i)));
  const seen = [];
  assert.deepEqual(await flush(s, async (o) => void seen.push(o.id)), { sent: 2, stopped: "" });
  assert.deepEqual(seen, ["a", "b"]);
  assert.deepEqual(load(s), { queue: [], failed: [] });
});

for (const [name, error, stopped] of [
  ["no answer", new TypeError("fetch failed"), "offline"],
  ["server down behind Tailscale", fail(502), "offline"],
  ["wrong key", fail(401), "key"],
]) {
  test(`keeps everything on ${name}`, async () => {
    const s = memory();
    ["a", "b"].forEach((i) => enqueue(s, op(i)));
    const r = await flush(s, async () => {
      throw error;
    });
    assert.deepEqual(r, { sent: 0, stopped });
    assert.equal(load(s).queue.length, 2);
  });
}

test("a refused item is set aside and the rest still go; it can be retried or dropped", async () => {
  const s = memory();
  ["bad", "good"].forEach((i) => enqueue(s, op(i)));
  const r = await flush(s, async (o) => {
    if (o.id === "bad") throw fail(422);
  });
  assert.equal(r.sent, 1);
  assert.equal(load(s).failed[0].error, "status 422");
  retry(s, "bad");
  assert.deepEqual([load(s).queue.length, load(s).failed.length], [1, 0]);
  assert.equal("error" in load(s).queue[0], false);
  discard(s, "bad");
  assert.equal(load(s).queue.length, 0);
});

test("a tap made while sending is not lost", async () => {
  const s = memory();
  enqueue(s, op("a"));
  await flush(s, async (o) => {
    if (o.id === "a") enqueue(s, op("b"));
  });
  assert.equal(load(s).queue.length, 0);
});

test("waiting items show in the value", () => {
  const q = [op("a", { value: 2 }), op("b", { value: 3 }), op("c", { habitId: 2 }), op("d", { date: "2026-12-02" })];
  assert.equal(withPending(1, q, 1, "2026-12-03", "count"), 6);
  assert.equal(withPending(null, [op("a", { mode: "set", value: 0 })], 1, "2026-12-03", "check"), 0);
  assert.equal(withPending(1, [op("a")], 1, "2026-12-03", "check"), 1);
});

test("ids are long and differ", () => {
  assert.match(newId(), /^[0-9a-f]{32}$/);
  assert.notEqual(newId(), newId());
});
