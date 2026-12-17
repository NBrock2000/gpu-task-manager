import { test } from "node:test";
import assert from "node:assert/strict";
import { startPolling } from "../src/poll.ts";

const flush = () => new Promise<void>((resolve) => setImmediate(resolve));

test("fetches right away, then about once a second, handing each result on", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let calls = 0;
  const seen: number[] = [];
  startPolling({ fetchReadings: async () => ++calls, onReadings: (r) => seen.push(r), onError: () => {} });

  await flush();
  assert.deepEqual(seen, [1]);

  t.mock.timers.tick(999);
  await flush();
  assert.deepEqual(seen, [1]);

  t.mock.timers.tick(1);
  await flush();
  assert.deepEqual(seen, [1, 2]);

  t.mock.timers.tick(1000);
  await flush();
  assert.deepEqual(seen, [1, 2, 3]);
});

test("a failed fetch is reported and polling carries on", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let calls = 0;
  const seen: string[] = [];
  const errors: unknown[] = [];
  startPolling({
    fetchReadings: async () => {
      calls++;
      if (calls === 1) throw new Error("server restarting");
      return "ok";
    },
    onReadings: (r) => seen.push(r),
    onError: (e) => errors.push(e),
  });

  await flush();
  assert.equal(errors.length, 1);

  t.mock.timers.tick(1000);
  await flush();
  assert.deepEqual(seen, ["ok"]);
});

test("stop ends polling", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let calls = 0;
  const stop = startPolling({ fetchReadings: async () => ++calls, onReadings: () => {}, onError: () => {} });
  await flush();
  stop();
  t.mock.timers.tick(5000);
  await flush();
  assert.equal(calls, 1);
});
