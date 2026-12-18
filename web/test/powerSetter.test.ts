import { test } from "node:test";
import assert from "node:assert/strict";
import { openPowerSetter, powerSetterChanged, renderPowerSetter } from "../src/powerSetter.ts";
import { renderPage } from "../src/render.ts";
import type { CardReading, Readings } from "../src/readings.ts";

const card: CardReading = {
  index: 1,
  name: "Tesla V100-SXM2-32GB",
  utilization_percent: 50,
  vram_used_bytes: 0,
  vram_total_bytes: 32 * 1024 ** 3,
  gpu_temperature_c: 50,
  vram_temperature_c: 52,
  power_draw_watts: 120,
  power_limit_watts: 180,
  power_limit_min_watts: 150,
  power_limit_max_watts: 300,
  boot_power_limit_watts: 180,
  sm_clock_mhz: 1530,
  memory_clock_mhz: 877,
  thermal_throttle: false,
  processes: [],
};

const readings: Readings = {
  system_memory: { used_bytes: 1, total_bytes: 2 },
  cards: [{ ...card, index: 0 }, card],
  temperature_thresholds: { gpu: { amber_c: 75, red_c: 85 }, vram: { amber_c: 85, red_c: 95 } },
};

const columnOf = (html: string, index: number): string => html.split('data-testid="card-column"')[index + 1];

test("each Card's power section has a Power limit button for that Card", () => {
  const html = renderPage(readings);
  for (const index of [0, 1]) {
    const power = columnOf(html, index).split('data-testid="card-power"')[1].split('data-testid="card-clocks"')[0];
    assert.match(power, new RegExp(`<button[^>]*data-power-limit-card="${index}"[^>]*>Power limit</button>`));
  }
});

test("the open setter's Card button is marked expanded", () => {
  const html = renderPage(readings, { powerSetterCard: 1 });
  assert.match(columnOf(html, 1), /data-power-limit-card="1"[^>]*aria-expanded="true"/);
  assert.match(columnOf(html, 0), /data-power-limit-card="0"[^>]*aria-expanded="false"/);
});

test("the slider runs over the Card's own reported range and starts at its live Power limit", () => {
  const html = renderPowerSetter(openPowerSetter({ ...card, power_limit_min_watts: 100, power_limit_max_watts: 250 }, false));
  assert.match(html, /<input type="range"[^>]*min="100"[^>]*max="250"[^>]*step="1"[^>]*value="180"/);
  assert.match(html, /Card 1 Power limit/);
  assert.match(html, /data-testid="power-setter-watts">180 W</);
});

test("a fractional reported range is narrowed to whole watts inside it", () => {
  const html = renderPowerSetter(openPowerSetter({ ...card, power_limit_min_watts: 100.5, power_limit_max_watts: 249.9 }, false));
  assert.match(html, /min="101"[^>]*max="249"/);
});

test("the password field shows only while the browser is locked", () => {
  const locked = renderPowerSetter(openPowerSetter(card, false));
  const unlocked = renderPowerSetter(openPowerSetter(card, true));
  assert.match(locked, /type="password"/);
  assert.match(locked, /Power password/);
  assert.doesNotMatch(unlocked, /type="password"/);
  assert.match(unlocked, /unlocked/i);
});

test("an error is shown as an alert, escaped", () => {
  const html = renderPowerSetter({ ...openPowerSetter(card, false), error: "Wrong power password. <b>" });
  assert.match(html, /role="alert"[^>]*>Wrong power password\. &lt;b&gt;</);
  assert.doesNotMatch(renderPowerSetter(openPowerSetter(card, false)), /role="alert"/);
});

test("after a change whose Boot power limit was not saved, the setter stays open and explains why", () => {
  const problem = "Card 1 is now at 250 W, but its Boot power limit was not saved because <the file> does not exist.";
  const state = powerSetterChanged({ ...openPowerSetter(card, false), watts: 250, busy: true }, 250, problem);
  const html = renderPowerSetter(state);

  assert.match(
    html,
    /data-testid="power-setter-boot-problem"[^>]*>Card 1 is now at 250 W, but its Boot power limit was not saved because &lt;the file&gt; does not exist\.</,
  );
  assert.match(html, /Now <span class="num">250 W<\/span>/);
  assert.match(html, /<button type="button" data-power-setter="cancel">Close<\/button>/);
  assert.equal(state.busy, false);
  assert.equal(state.unlocked, true);
});

test("the Boot power limit problem is not shown before a change", () => {
  assert.doesNotMatch(renderPowerSetter(openPowerSetter(card, true)), /power-setter-boot-problem/);
});

test("while a change is being applied the button is disabled", () => {
  const html = renderPowerSetter({ ...openPowerSetter(card, true), busy: true });
  assert.match(html, /<button type="submit"[^>]*disabled/);
});
