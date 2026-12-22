import { test } from "node:test";
import assert from "node:assert/strict";
import { renderOtherMachine, watchOtherMachine, type OtherMachineView } from "../src/otherMachines.ts";
import type { FetchLike } from "../src/powerApi.ts";
import type { CardReading, Readings } from "../src/readings.ts";
import type { History } from "../src/history.ts";

const GIB = 1024 ** 3;
const POD = { name: "Pod", address: "http://gpu-bridge-pod:7070" };

const rtxPro6000: CardReading = {
  index: 0,
  name: "NVIDIA RTX PRO 6000 Blackwell Workstation Edition",
  utilization_percent: 64,
  vram_used_bytes: 40 * GIB,
  vram_total_bytes: 96 * GIB,
  gpu_temperature_c: 58,
  vram_temperature_c: 0,
  power_draw_watts: 410,
  power_limit_watts: 600,
  power_limit_min_watts: 150,
  power_limit_max_watts: 600,
  boot_power_limit_watts: null,
  sm_clock_mhz: 2400,
  memory_clock_mhz: 14000,
  thermal_throttle: false,
  processes: [],
};

const podReadings: Readings = {
  system_memory: { used_bytes: 20 * GIB, total_bytes: 128 * GIB },
  cards: [rtxPro6000],
  temperature_thresholds: { gpu: { amber_c: 75, red_c: 85 }, vram: { amber_c: 85, red_c: 95 } },
  read_only: true,
};

const podHistory = (time: number): History => ({
  window_seconds: 3600,
  times: [time],
  cards: [{ index: 0, utilization_percent: [64] }],
});

// A pod that answers while `up()` says so, and otherwise can't be reached.
function fakePod(up: () => boolean, readings: Readings = podReadings, urls: string[] = []): FetchLike {
  let time = 100;
  return async (url) => {
    urls.push(url);
    if (!up()) throw new TypeError("Failed to fetch");
    const body = url.includes("/api/readings") ? readings : podHistory(time++);
    return { ok: true, status: 200, json: async () => body };
  };
}

const flush = async () => {
  for (let i = 0; i < 5; i++) await new Promise<void>((resolve) => setImmediate(resolve));
};

function watch(fetch: FetchLike, t: { mock: { timers: { enable: (o: { apis: "setTimeout"[] }) => void } } }) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const views: OtherMachineView[] = [];
  const stop = watchOtherMachine(POD, { fetch, onChange: (view) => views.push(view) });
  return { views, latest: () => views.at(-1)!, stop };
}

test("an other Machine that answers shows its name and its Cards, read from its own address", async (t) => {
  const urls: string[] = [];
  const { latest, stop } = watch(fakePod(() => true, podReadings, urls), t);
  await flush();
  stop();

  assert.deepEqual(urls.sort(), ["http://gpu-bridge-pod:7070/api/history", "http://gpu-bridge-pod:7070/api/readings"]);
  const html = renderOtherMachine(latest());
  assert.match(html, /<h2[^>]*>Pod<\/h2>/);
  assert.match(html, /RTX PRO 6000/);
  assert.match(html, /VRAM GB of 96/);
  assert.equal(html.split('data-testid="card-column"').length - 1, 1);
  assert.doesNotMatch(html, /not connected/);
});

test("an other Machine shows its Cards' utilization and VRAM but no temperatures", () => {
  const html = renderOtherMachine({ machine: POD, connected: true, readings: podReadings, history: podHistory(100) });
  assert.match(html, /data-testid="gauge-utilization"/);
  assert.match(html, /data-testid="gauge-vram"/);
  assert.doesNotMatch(html, /gauge-gpu-temperature|gauge-vram-temperature|°C/);
});

test("an other Machine refreshes like the main one, asking only for newer history", async (t) => {
  const urls: string[] = [];
  const { latest, stop } = watch(fakePod(() => true, podReadings, urls), t);
  await flush();
  t.mock.timers.tick(1000);
  await flush();
  stop();

  assert.ok(urls.includes("http://gpu-bridge-pod:7070/api/history?since=100"));
  assert.deepEqual(latest().history.times, [100, 101]);
});

test("an other Machine that can't be reached shows one dimmed 'not connected' line and no Cards", async (t) => {
  const { latest, stop } = watch(fakePod(() => false), t);
  await flush();
  stop();

  const html = renderOtherMachine(latest());
  assert.match(html, /class="[^"]*muted[^"]*"[^>]*>Pod: not connected</);
  assert.doesNotMatch(html, /card-column/);
});

test("before it first answers an other Machine also shows as not connected", () => {
  const html = renderOtherMachine({ machine: POD, connected: false, history: { window_seconds: 3600, times: [], cards: [] } });
  assert.match(html, /Pod: not connected/);
});

test("an other Machine that goes away and comes back shows its Cards again by itself", async (t) => {
  let up = true;
  const { latest, stop } = watch(fakePod(() => up), t);
  await flush();
  assert.match(renderOtherMachine(latest()), /card-column/);

  up = false;
  t.mock.timers.tick(1000);
  await flush();
  assert.match(renderOtherMachine(latest()), /Pod: not connected/);
  assert.doesNotMatch(renderOtherMachine(latest()), /card-column/);

  up = true;
  t.mock.timers.tick(1000);
  await flush();
  stop();
  assert.match(renderOtherMachine(latest()), /card-column/);
});

test("an other Machine that never answers counts as not connected after a few seconds", async (t) => {
  const hanging: FetchLike = (_url, init) =>
    new Promise((_resolve, reject) => init?.signal?.addEventListener("abort", () => reject(new Error("aborted"))));
  const { views, stop } = watch(hanging, t);
  await flush();
  assert.equal(views.length, 0);

  t.mock.timers.tick(5000);
  await flush();
  stop();
  assert.equal(views.at(-1)?.connected, false);
});

test("an answer that isn't OK counts as not connected", async (t) => {
  const broken: FetchLike = async () => ({ ok: false, status: 502, json: async () => ({}) });
  const { latest, stop } = watch(broken, t);
  await flush();
  stop();
  assert.equal(latest().connected, false);
});

test("other Machines never show a Power limit button, even when not read-only", async (t) => {
  const { latest, stop } = watch(fakePod(() => true, { ...podReadings, read_only: false }), t);
  await flush();
  stop();
  assert.doesNotMatch(renderOtherMachine(latest()), /power-limit-button/);
});

test("other Machine names are escaped", () => {
  const html = renderOtherMachine({
    machine: { name: "<b>Pod</b>", address: POD.address },
    connected: false,
    history: { window_seconds: 3600, times: [], cards: [] },
  });
  assert.match(html, /&lt;b&gt;Pod&lt;\/b&gt;: not connected/);
});
