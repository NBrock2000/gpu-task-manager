// Turns one Readings snapshot into the page's HTML. Pure: no DOM, no fetch.

import { EMPTY_HISTORY, latestTime, utilizationSeries } from "./history.ts";
import type { History, UtilizationPoint } from "./history.ts";
import type { CardReading, GpuProcessReading, Readings, TemperatureThresholds, Threshold } from "./readings.ts";

const GIB = 1024 ** 3;

const gb = (bytes: number): string => (bytes / GIB).toFixed(1);

const pct = (part: number, whole: number): number => (whole > 0 ? (part / whole) * 100 : 0);

// Up to 4 decimals, trailing zeros dropped: 12.5, 37.5, 33.3333.
const cssPct = (value: number): string => `${Number(value.toFixed(4))}%`;

const clamp = (value: number, low: number, high: number): number => Math.min(high, Math.max(low, value));

// Card 0 and 1 have their own colors; any further Cards cycle through them.
const cardColor = (index: number): string => `var(--card${index % 2})`;

export const escapeHtml = (text: string): string =>
  text.replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]!);

type TemperatureLevel = "ok" | "amber" | "red";

// "none": the Card doesn't report this temperature.
type GaugeLevel = TemperatureLevel | "none";

const temperatureLevel = (celsius: number, threshold: Threshold): TemperatureLevel =>
  celsius >= threshold.red_c ? "red" : celsius >= threshold.amber_c ? "amber" : "ok";

const LEVEL_COLORS: Record<TemperatureLevel, string> = { ok: "var(--ok)", amber: "var(--warn)", red: "var(--crit)" };

function gauge(testId: string, percent: number, color: string, value: string, label: string, level?: GaugeLevel): string {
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

// Temperature gauges run from 0 to 100 °C; the color carries the alert.
// A Card that doesn't report a temperature gets an empty gauge saying so, never "0°C".
function temperatureGauge(testId: string, celsius: number | null | undefined, threshold: Threshold, label: string): string {
  if (celsius === null || celsius === undefined) {
    return gauge(testId, 0, "var(--track)", "—", `${label} (not reported)`, "none");
  }
  const level = temperatureLevel(celsius, threshold);
  return gauge(testId, celsius, LEVEL_COLORS[level], `${celsius}°C`, label, level);
}

const thermalThrottleBadge = (card: CardReading): string =>
  card.thermal_throttle
    ? `<span class="badge" data-testid="thermal-throttle" title="This Card is slowing itself down because it is too hot">Thermal throttle</span>`
    : "";

export type ProcessSortKey = "pid" | "name" | "user" | "vram" | "compute";

// Which header the GPU Process tables are sorted by. Kept by the caller (app.ts)
// so it survives the once-a-second redraw.
export type ProcessSort = { key: ProcessSortKey; descending: boolean };

export const DEFAULT_PROCESS_SORT: ProcessSort = { key: "vram", descending: true };

const PROCESS_COLUMNS: { key: ProcessSortKey; label: string; numeric: boolean }[] = [
  { key: "pid", label: "PID", numeric: false },
  { key: "name", label: "Process", numeric: false },
  { key: "user", label: "User", numeric: false },
  { key: "vram", label: "VRAM", numeric: true },
  { key: "compute", label: "Compute", numeric: true },
];

// A header clicked again reverses; a new header starts with names A to Z and
// amounts largest first.
export function nextSort(current: ProcessSort, key: ProcessSortKey): ProcessSort {
  if (current.key === key) return { key, descending: !current.descending };
  return { key, descending: key === "vram" || key === "compute" };
}

const compareProcesses: Record<ProcessSortKey, (a: GpuProcessReading, b: GpuProcessReading) => number> = {
  pid: (a, b) => a.pid - b.pid,
  name: (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }),
  user: (a, b) => a.user.localeCompare(b.user, undefined, { sensitivity: "base" }),
  vram: (a, b) => a.vram_used_bytes - b.vram_used_bytes,
  // n/a counts as less than any reported compute %.
  compute: (a, b) => (a.compute_percent ?? -1) - (b.compute_percent ?? -1),
};

function sortProcesses(processes: GpuProcessReading[], sort: ProcessSort): GpuProcessReading[] {
  const compare = compareProcesses[sort.key];
  const direction = sort.descending ? -1 : 1;
  return processes.slice().sort((a, b) => direction * compare(a, b) || a.pid - b.pid);
}

function processRow(process: GpuProcessReading): string {
  const compute =
    process.compute_percent === null
      ? `<span class="muted" title="NVIDIA reported nothing for this second">n/a</span>`
      : `${process.compute_percent}%`;
  return `<tr data-testid="process-row">
      <td class="num">${process.pid}</td>
      <td title="${escapeHtml(process.command_line)}"><b>${escapeHtml(process.name)}</b></td>
      <td>${escapeHtml(process.user)}</td>
      <td class="r num">${gb(process.vram_used_bytes)} GB</td>
      <td class="r num">${compute}</td>
    </tr>`;
}

function processHeader(column: (typeof PROCESS_COLUMNS)[number], sort: ProcessSort): string {
  const active = column.key === sort.key;
  const ariaSort = active ? (sort.descending ? "descending" : "ascending") : "none";
  const arrow = active ? (sort.descending ? " ▼" : " ▲") : "";
  return `<th${column.numeric ? ' class="r"' : ""} data-sort="${column.key}" aria-sort="${ariaSort}" title="Sort by ${column.label}">${column.label}<span class="arrow">${arrow}</span></th>`;
}

function processTable(processes: GpuProcessReading[], sort: ProcessSort): string {
  if (processes.length === 0) {
    return `<p class="note" data-testid="no-processes">No GPU Processes are using this Card.</p>`;
  }
  const head = PROCESS_COLUMNS.map((column) => processHeader(column, sort)).join("");
  return `<div class="tablewrap"><table class="processes"><thead><tr>${head}</tr></thead>
    <tbody>${sortProcesses(processes, sort).map(processRow).join("")}</tbody></table></div>`;
}

function cardColumn(
  card: CardReading,
  thresholds: TemperatureThresholds,
  sort: ProcessSort,
  history: History,
  powerSetterCard: number | undefined,
  readOnly: boolean,
): string {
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
        ${readOnly ? "" : powerLimitControls(card, powerSetterCard)}
      </div>
      <div class="row" data-testid="card-clocks"><span class="muted">Clocks</span>
        <span>SM <span class="num">${card.sm_clock_mhz} MHz</span> · Memory <span class="num">${card.memory_clock_mhz} MHz</span></span></div>
    </div>
    ${utilizationGraph(utilizationSeries(history, card.index), latestTime(history), history.window_seconds, color)}
    <div class="card-processes">${processTable(card.processes, sort)}</div>
  </section>`;
}

// The Power limit button and the Boot power limit note; a read-only app shows neither.
const powerLimitControls = (card: CardReading, powerSetterCard: number | undefined): string =>
  `<button type="button" class="power-limit-button" data-power-limit-card="${card.index}" aria-haspopup="dialog" aria-expanded="${powerSetterCard === card.index}" title="Change Card ${card.index}'s Power limit (needs the power password)">Power limit</button>${bootPowerLimitNote(card)}`;

// Shown while the live Power limit differs from the Boot power limit (for example after a
// manual `nvidia-smi -pl`). Compared in whole watts, as shown.
function bootPowerLimitNote(card: CardReading): string {
  if (card.boot_power_limit_watts === null) return "";
  const boot = Math.round(card.boot_power_limit_watts);
  if (boot === Math.round(card.power_limit_watts)) return "";
  return `<p class="note boot-power-limit" data-testid="boot-power-limit-note" title="Card ${card.index}'s Boot power limit is ${boot} W">returns to ${boot} W after reboot</p>`;
}

export type RenderOptions = {
  // How the GPU Process tables are sorted (default: VRAM, largest first).
  sort?: ProcessSort;
  // The page's copy of the server's history, for the utilization graphs (default: none yet).
  history?: History;
  // The Card whose Power limit setter is open, if any (its button shows as expanded).
  powerSetterCard?: number;
  // Show no Power limit setter even if the readings don't say read-only (other Machines).
  readOnly?: boolean;
};

export function renderPage(
  readings: Readings,
  { sort = DEFAULT_PROCESS_SORT, history = EMPTY_HISTORY, powerSetterCard, readOnly = false }: RenderOptions = {},
): string {
  return `${topStrip(readings)}
  <div class="card-columns">${readings.cards
    .map((card) => cardColumn(card, readings.temperature_thresholds, sort, history, powerSetterCard, readOnly || readings.read_only === true))
    .join("")}</div>`;
}
