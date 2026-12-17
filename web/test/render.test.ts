import { test } from "node:test";
import assert from "node:assert/strict";
import { renderPage } from "../src/render.ts";
import type { CardReading, Readings } from "../src/readings.ts";

const GIB = 1024 ** 3;

const v100: Omit<CardReading, "index" | "utilization_percent" | "vram_used_bytes"> = {
  name: "Tesla V100-SXM2-32GB",
  vram_total_bytes: 32 * GIB,
  gpu_temperature_c: 52,
  vram_temperature_c: 55,
  power_draw_watts: 121.4,
  power_limit_watts: 180,
  power_limit_min_watts: 150,
  power_limit_max_watts: 300,
  sm_clock_mhz: 1530,
  memory_clock_mhz: 877,
  thermal_throttle: false,
};

const readings: Readings = {
  system_memory: { used_bytes: 12.5 * GIB, total_bytes: 64 * GIB },
  cards: [
    { ...v100, index: 0, utilization_percent: 37, vram_used_bytes: 8 * GIB },
    { ...v100, index: 1, utilization_percent: 91, vram_used_bytes: 24 * GIB, gpu_temperature_c: 71, vram_temperature_c: 74, power_draw_watts: 179.6, sm_clock_mhz: 1290 },
  ],
  temperature_thresholds: { gpu: { amber_c: 75, red_c: 85 }, vram: { amber_c: 85, red_c: 95 } },
};

const withCard = (changes: Partial<CardReading>): Readings => ({ ...readings, cards: [{ ...readings.cards[0], ...changes }] });

function section(html: string, testId: string): string {
  const start = html.indexOf(`data-testid="${testId}"`);
  assert.notEqual(start, -1, `missing ${testId}`);
  return html.slice(start);
}

test("top strip shows System memory used of total", () => {
  const strip = section(renderPage(readings), "system-memory");
  assert.match(strip, /System memory/);
  assert.match(strip, /12\.5 \/ 64\.0 GB/);
});

test("top strip shows total VRAM used of total across all Cards", () => {
  const strip = section(renderPage(readings), "vram-total");
  assert.match(strip, /VRAM, all Cards/);
  assert.match(strip, /32\.0 \/ 64\.0 GB/);
});

test("total VRAM bar is split by Card, each share sized against the total and labeled", () => {
  const html = renderPage(readings);
  // 8 of 64 GB is 12.5%; 24 of 64 GB is 37.5%.
  assert.match(html, /data-testid="vram-share-0"[^>]*style="width:12\.5%/);
  assert.match(html, /data-testid="vram-share-1"[^>]*style="width:37\.5%/);
  assert.match(html, /Card 0 <span[^>]*>8\.0 GB/);
  assert.match(html, /Card 1 <span[^>]*>24\.0 GB/);
});

test("one column per Card, headed with Card number and model name", () => {
  const html = renderPage(readings);
  assert.equal(html.match(/data-testid="card-column"/g)?.length, 2);
  assert.match(section(html, "card-column"), /Card 0<\/h2>\s*<span[^>]*>Tesla V100-SXM2-32GB/);
});

test("each Card column has Utilization and VRAM gauges with that Card's readings", () => {
  const html = renderPage(readings);
  const second = html.slice(html.lastIndexOf('data-testid="card-column"'));
  assert.match(second, /data-testid="gauge-utilization"[\s\S]*?91%[\s\S]*?Utilization/);
  assert.match(second, /data-testid="gauge-vram"[\s\S]*?24\.0[\s\S]*?VRAM GB of 32/);
});

test("Card names from the server are escaped", () => {
  const html = renderPage({ ...readings, cards: [{ ...readings.cards[0], name: "<b>x</b>" }] });
  assert.doesNotMatch(html, /<b>x<\/b>/);
  assert.match(html, /&lt;b&gt;x&lt;\/b&gt;/);
});

test("each Card column also has GPU temperature and VRAM temperature gauges", () => {
  const html = renderPage(readings);
  const second = html.slice(html.lastIndexOf('data-testid="card-column"'));
  assert.equal(second.match(/class="gauge"/g)?.length, 4);
  assert.match(second, /data-testid="gauge-gpu-temperature"[\s\S]*?71°C[\s\S]*?GPU temp/);
  assert.match(second, /data-testid="gauge-vram-temperature"[\s\S]*?74°C[\s\S]*?VRAM temp/);
});

test("each Card column shows power draw against its Power limit, and SM and memory clocks", () => {
  const html = renderPage(readings);
  const second = html.slice(html.lastIndexOf('data-testid="card-column"'));
  assert.match(section(second, "card-power"), /Power[\s\S]*?180 \/ 180 W/);
  assert.match(section(second, "card-clocks"), /SM[\s\S]*?1290 MHz[\s\S]*?Memory[\s\S]*?877 MHz/);
});

const gaugeLevel = (html: string, testId: string): string | undefined =>
  html.match(new RegExp(`data-testid="${testId}" data-level="([a-z]+)"`))?.[1];

test("GPU temperature turns amber at 75 °C and red at 85 °C by default", () => {
  const level = (c: number) => gaugeLevel(renderPage(withCard({ gpu_temperature_c: c })), "gauge-gpu-temperature");
  assert.deepEqual([level(74), level(75), level(84), level(85)], ["ok", "amber", "amber", "red"]);
});

test("VRAM temperature turns amber at 85 °C and red at 95 °C by default", () => {
  const level = (c: number) => gaugeLevel(renderPage(withCard({ vram_temperature_c: c })), "gauge-vram-temperature");
  assert.deepEqual([level(84), level(85), level(94), level(95)], ["ok", "amber", "amber", "red"]);
});

test("temperature colors follow the thresholds from the config file", () => {
  const html = renderPage({
    ...withCard({ gpu_temperature_c: 66, vram_temperature_c: 66 }),
    temperature_thresholds: { gpu: { amber_c: 60, red_c: 65 }, vram: { amber_c: 60, red_c: 70 } },
  });
  assert.equal(gaugeLevel(html, "gauge-gpu-temperature"), "red");
  assert.equal(gaugeLevel(html, "gauge-vram-temperature"), "amber");
  assert.match(html, /data-testid="gauge-gpu-temperature"[\s\S]*?stroke="var\(--crit\)"/);
});

test("the Thermal throttle badge shows only while the Card reports Thermal throttle", () => {
  assert.match(section(renderPage(withCard({ thermal_throttle: true })), "card-column"), /data-testid="thermal-throttle"[^>]*>Thermal throttle/);
  assert.doesNotMatch(renderPage(readings), /thermal-throttle/);
});

test("a Card held at its Power limit shows no badge", () => {
  const html = renderPage(withCard({ power_draw_watts: 180, sm_clock_mhz: 1290, thermal_throttle: false }));
  assert.doesNotMatch(html, /thermal-throttle|badge/);
});
