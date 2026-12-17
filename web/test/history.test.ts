import { test } from "node:test";
import assert from "node:assert/strict";
import { latestTime, mergeHistory, utilizationSeries } from "../src/history.ts";
import type { History } from "../src/history.ts";

const history: History = {
  window_seconds: 3600,
  times: [1000, 1001],
  cards: [
    { index: 0, utilization_percent: [10, 20] },
    { index: 1, utilization_percent: [90, 80] },
  ],
};

test("merging appends newer samples to each Card's series", () => {
  const merged = mergeHistory(history, {
    window_seconds: 3600,
    times: [1002],
    cards: [
      { index: 0, utilization_percent: [30] },
      { index: 1, utilization_percent: [70] },
    ],
  });
  assert.deepEqual(merged, {
    window_seconds: 3600,
    times: [1000, 1001, 1002],
    cards: [
      { index: 0, utilization_percent: [10, 20, 30] },
      { index: 1, utilization_percent: [90, 80, 70] },
    ],
  });
});

test("merging drops samples that have fallen out of the window", () => {
  const merged = mergeHistory(history, {
    window_seconds: 3600,
    times: [4601],
    cards: [
      { index: 0, utilization_percent: [5] },
      { index: 1, utilization_percent: [6] },
    ],
  });
  // 4601 - 3600 = 1001 is exactly an hour old, so 1000 and 1001 both go.
  assert.deepEqual(merged.times, [4601]);
  assert.deepEqual(merged.cards[0].utilization_percent, [5]);
});

test("merging nothing new leaves the history as it was", () => {
  const merged = mergeHistory(history, { window_seconds: 3600, times: [], cards: [] });
  assert.deepEqual(merged, history);
});

test("latest time is the newest sample's time, or undefined for an empty history", () => {
  assert.equal(latestTime(history), 1001);
  assert.equal(latestTime({ window_seconds: 3600, times: [], cards: [] }), undefined);
});

test("a Card's utilization series pairs each sample time with its value", () => {
  assert.deepEqual(utilizationSeries(history, 1), [
    { time: 1000, percent: 90 },
    { time: 1001, percent: 80 },
  ]);
  assert.deepEqual(utilizationSeries(history, 7), []);
});
