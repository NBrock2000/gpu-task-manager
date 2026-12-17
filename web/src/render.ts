// Turns one Readings snapshot into the page's HTML. Pure: no DOM, no fetch.

import type { CardReading, Readings, TemperatureThresholds, Threshold } from "./readings.ts";

const GIB = 1024 ** 3;

const gb = (bytes: number): string => (bytes / GIB).toFixed(1);

const pct = (part: number, whole: number): number => (whole > 0 ? (part / whole) * 100 : 0);

// Up to 4 decimals, trailing zeros dropped: 12.5, 37.5, 33.3333.
const cssPct = (value: number): string => `${Number(value.toFixed(4))}%`;

const clamp = (value: number, low: number, high: number): number => Math.min(high, Math.max(low, value));

// Card 0 and 1 have their own colors; any further Cards cycle through them.
const cardColor = (index: number): string => `var(--card${index % 2})`;

const escapeHtml = (text: string): string =>
  text.replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]!);

type TemperatureLevel = "ok" | "amber" | "red";

const temperatureLevel = (celsius: number, threshold: Threshold): TemperatureLevel =>
  celsius >= threshold.red_c ? "red" : celsius >= threshold.amber_c ? "amber" : "ok";

const LEVEL_COLORS: Record<TemperatureLevel, string> = { ok: "var(--ok)", amber: "var(--warn)", red: "var(--crit)" };

function gauge(testId: string, percent: number, color: string, value: string, label: string, level?: TemperatureLevel): string {
  const radius = 40;
  const arc = Math.PI * radius;
  const filled = (clamp(percent, 0, 100) / 100) * arc;
  const levelAttr = level ? ` data-level="${level}"` : "";
  return `<div class="gauge" data-testid="${testId}"${levelAttr}>
    <svg viewBox="0 0 100 62" role="img" aria-label="${label}: ${value}">
      <path d="M10,55 A40,40 0 0 1 90,55" fill="none" stroke="var(--track)" stroke-width="9" stroke-linecap="round"/>
      <path d="M10,55 A40,40 0 0 1 90,55" fill="none" stroke="${color}" stroke-width="9" stroke-linecap="round" stroke-dasharray="${filled.toFixed(2)} ${arc.toFixed(2)}"/>
      <text x="50" y="52" text-anchor="middle" class="gauge-value">${value}</text>
    </svg>
    <div class="lbl">${label}</div>
  </div>`;
}

function topStrip(readings: Readings): string {
  const memory = readings.system_memory;
  const vramUsed = readings.cards.reduce((sum, card) => sum + card.vram_used_bytes, 0);
  const vramTotal = readings.cards.reduce((sum, card) => sum + card.vram_total_bytes, 0);
  return `<section class="panel strip">
    <div data-testid="system-memory">
      <div class="row"><span class="lbl">System memory</span><span class="num">${gb(memory.used_bytes)} / ${gb(memory.total_bytes)} GB</span></div>
      <div class="bar"><span style="width:${cssPct(pct(memory.used_bytes, memory.total_bytes))};background:var(--system)"></span></div>
    </div>
    <div data-testid="vram-total">
      <div class="row"><span class="lbl">VRAM, all Cards</span><span class="num">${gb(vramUsed)} / ${gb(vramTotal)} GB</span></div>
      <div class="bar">${readings.cards
        .map(
          (card) =>
            `<span data-testid="vram-share-${card.index}" style="width:${cssPct(pct(card.vram_used_bytes, vramTotal))};background:${cardColor(card.index)}" title="Card ${card.index}: ${gb(card.vram_used_bytes)} GB"></span>`,
        )
        .join("")}</div>
      <div class="legend">${readings.cards
        .map(
          (card) =>
            `<span><i class="dot" style="background:${cardColor(card.index)}"></i>Card ${card.index} <span class="num muted">${gb(card.vram_used_bytes)} GB</span></span>`,
        )
        .join("")}</div>
    </div>
  </section>`;
}

// Temperature gauges run from 0 to 100 °C; the color carries the alert.
function temperatureGauge(testId: string, celsius: number, threshold: Threshold, label: string): string {
  const level = temperatureLevel(celsius, threshold);
  return gauge(testId, celsius, LEVEL_COLORS[level], `${celsius}°C`, label, level);
}

const thermalThrottleBadge = (card: CardReading): string =>
  card.thermal_throttle
    ? `<span class="badge" data-testid="thermal-throttle" title="This Card is slowing itself down because it is too hot">Thermal throttle</span>`
    : "";

function cardColumn(card: CardReading, thresholds: TemperatureThresholds): string {
  const color = cardColor(card.index);
  const powerLimit = Math.round(card.power_limit_watts);
  return `<section class="panel card-column" data-testid="card-column" style="--card:${color}">
    <header class="card-head"><h2>Card ${card.index}</h2>
      <span class="muted">${escapeHtml(card.name)}</span>${thermalThrottleBadge(card)}</header>
    <div class="gauges">
      ${gauge("gauge-utilization", card.utilization_percent, color, `${card.utilization_percent}%`, "Utilization")}
      ${gauge("gauge-vram", pct(card.vram_used_bytes, card.vram_total_bytes), color, gb(card.vram_used_bytes), `VRAM GB of ${Math.round(card.vram_total_bytes / GIB)}`)}
      ${temperatureGauge("gauge-gpu-temperature", card.gpu_temperature_c, thresholds.gpu, "GPU temp")}
      ${temperatureGauge("gauge-vram-temperature", card.vram_temperature_c, thresholds.vram, "VRAM temp")}
    </div>
    <div class="card-rows">
      <div data-testid="card-power">
        <div class="row"><span class="muted">Power</span><span class="num">${Math.round(card.power_draw_watts)} / ${powerLimit} W</span></div>
        <div class="bar"><span style="width:${cssPct(clamp(pct(card.power_draw_watts, card.power_limit_watts), 0, 100))};background:${color}"></span></div>
      </div>
      <div class="row" data-testid="card-clocks"><span class="muted">Clocks</span>
        <span>SM <span class="num">${card.sm_clock_mhz} MHz</span> · Memory <span class="num">${card.memory_clock_mhz} MHz</span></span></div>
    </div>
  </section>`;
}

export function renderPage(readings: Readings): string {
  return `${topStrip(readings)}
  <div class="card-columns">${readings.cards.map((card) => cardColumn(card, readings.temperature_thresholds)).join("")}</div>`;
}
