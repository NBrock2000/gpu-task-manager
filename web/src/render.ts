// Turns one Readings snapshot into the page's HTML. Pure: no DOM, no fetch.

import { latestTime, utilizationSeries } from "./history.ts";
import type { History, UtilizationPoint } from "./history.ts";
import type { CardReading, Readings } from "./readings.ts";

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

function gauge(testId: string, percent: number, color: string, value: string, label: string): string {
  const radius = 40;
  const arc = Math.PI * radius;
  const filled = (clamp(percent, 0, 100) / 100) * arc;
  return `<div class="gauge" data-testid="${testId}">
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

const GRAPH_WIDTH = 300;
const GRAPH_HEIGHT = 44;

// Up to 2 decimals, trailing zeros dropped.
const coord = (value: number): string => String(Number(value.toFixed(2)));

// The window ends at `newest` (the latest sample time). Samples sharing a pixel column are
// averaged and drawn at the column's latest sample, so an hour of 1-second samples stays a
// 300-point line.
function utilizationGraph(points: UtilizationPoint[], newest: number | undefined, windowSeconds: number, color: string): string {
  const columns = new Map<number, { x: number; sum: number; count: number }>();
  if (newest !== undefined) {
    for (const { time, percent } of points) {
      const x = clamp((1 - (newest - time) / windowSeconds) * GRAPH_WIDTH, 0, GRAPH_WIDTH);
      const column = Math.min(GRAPH_WIDTH - 1, Math.floor(x));
      const entry = columns.get(column) ?? { x, sum: 0, count: 0 };
      columns.set(column, { x, sum: entry.sum + percent, count: entry.count + 1 });
    }
  }
  const vertices = [...columns.values()].map(({ x, sum, count }) => ({
    x: coord(x),
    y: coord(GRAPH_HEIGHT - (clamp(sum / count, 0, 100) / 100) * GRAPH_HEIGHT),
  }));
  const line = vertices.map(({ x, y }, i) => `${i ? "L" : "M"}${x},${y}`).join("");
  const shapes = line
    ? `<path class="graph-fill" d="${line}L${vertices.at(-1)!.x},${GRAPH_HEIGHT}L${vertices[0].x},${GRAPH_HEIGHT}Z" fill="${color}" fill-opacity=".14"/>
      <path class="graph-line" d="${line}" fill="none" stroke="${color}" stroke-width="1.6" vector-effect="non-scaling-stroke"/>`
    : "";
  return `<div class="graph" data-testid="utilization-graph">
    <svg viewBox="0 0 ${GRAPH_WIDTH} ${GRAPH_HEIGHT}" preserveAspectRatio="none" role="img" aria-label="Utilization over the last hour">
      <line x1="0" x2="${GRAPH_WIDTH}" y1="${GRAPH_HEIGHT / 2}" y2="${GRAPH_HEIGHT / 2}" stroke="var(--line)" stroke-dasharray="2 3" vector-effect="non-scaling-stroke"/>
      ${shapes}
    </svg>
    <div class="graph-caption"><span class="lbl">Utilization, last hour</span><span class="lbl">100%</span></div>
  </div>`;
}

function cardColumn(card: CardReading, history: History): string {
  const color = cardColor(card.index);
  return `<section class="panel card-column" data-testid="card-column" style="--card:${color}">
    <header class="card-head"><h2>Card ${card.index}</h2>
      <span class="muted">${escapeHtml(card.name)}</span></header>
    <div class="gauges">
      ${gauge("gauge-utilization", card.utilization_percent, color, `${card.utilization_percent}%`, "Utilization")}
      ${gauge("gauge-vram", pct(card.vram_used_bytes, card.vram_total_bytes), color, gb(card.vram_used_bytes), `VRAM GB of ${Math.round(card.vram_total_bytes / GIB)}`)}
    </div>
    ${utilizationGraph(utilizationSeries(history, card.index), latestTime(history), history.window_seconds, color)}
  </section>`;
}

const NO_HISTORY: History = { window_seconds: 3600, times: [], cards: [] };

export function renderPage(readings: Readings, history: History = NO_HISTORY): string {
  return `${topStrip(readings)}
  <div class="card-columns">${readings.cards.map((card) => cardColumn(card, history)).join("")}</div>`;
}
