import { test } from "node:test";
import assert from "node:assert/strict";
import { DEFAULT_PROCESS_SORT, nextSort, renderPage, type ProcessSortKey } from "../src/render.ts";
import type { CardReading, GpuProcessReading, Readings } from "../src/readings.ts";
import type { History } from "../src/history.ts";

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
  boot_power_limit_watts: 180,
  sm_clock_mhz: 1530,
  memory_clock_mhz: 877,
  thermal_throttle: false,
  processes: [],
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

const history: History = {
  window_seconds: 3600,
  times: [1000, 2800, 4600],
  cards: [
    { index: 0, utilization_percent: [0, 50, 100] },
    { index: 1, utilization_percent: [100, 100, 25] },
  ],
};

function graphLine(column: string): string | undefined {
  const graph = section(column, "utilization-graph");
  return graph.slice(0, graph.indexOf("</svg>")).match(/class="graph-line" d="([^"]*)"/)?.[1];
}

test("each Card column has a utilization graph of that Card's history across the last hour", () => {
  const html = renderPage(readings, { history: history });
  const first = section(html, "card-column");
  const second = html.slice(html.lastIndexOf('data-testid="card-column"'));
  // Graph is 300 wide and 44 tall: a sample an hour before the newest sits at the left edge,
  // the newest at the right, 100% at the top and 0% at the bottom.
  assert.equal(graphLine(first), "M0,44L150,22L300,0");
  assert.equal(graphLine(second), "M0,0L150,0L300,33");
  assert.match(section(first, "utilization-graph"), /Utilization, last hour/);
});

test("a utilization graph places samples by their time, leaving older empty space blank", () => {
  const recent: History = { window_seconds: 3600, times: [4500, 4600], cards: [{ index: 0, utilization_percent: [40, 60] }] };
  // 4500 is 100 s before the newest sample: 300 * (3500 / 3600) = 291.67.
  assert.equal(graphLine(section(renderPage(readings, { history: recent }), "card-column")), "M291.67,26.4L300,17.6");
});

test("a utilization graph averages samples that fall in the same pixel column", () => {
  // 12 s per pixel column: 4590 and 4600 share the right-most column.
  const busy: History = { window_seconds: 3600, times: [4590, 4600], cards: [{ index: 0, utilization_percent: [20, 80] }] };
  assert.equal(graphLine(section(renderPage(readings, { history: busy }), "card-column")), "M300,22");
});

test("before any history arrives each Card still shows an empty utilization graph", () => {
  const html = renderPage(readings);
  assert.equal(html.match(/data-testid="utilization-graph"/g)?.length, 2);
  assert.equal(graphLine(section(html, "card-column")), undefined);
});

test("each Card column also has GPU temperature and VRAM temperature gauges", () => {
  const html = renderPage(readings);
  const second = html.slice(html.lastIndexOf('data-testid="card-column"'));
  assert.equal(second.match(/class="gauge"/g)?.length, 4);
  assert.match(second, /data-testid="gauge-gpu-temperature"[\s\S]*?71°C[\s\S]*?GPU temp/);
  assert.match(second, /data-testid="gauge-vram-temperature"[\s\S]*?74°C[\s\S]*?VRAM temp/);
});

test("a Card that doesn't report its VRAM temperature shows that gauge as not reported, not 0 °C", () => {
  const html = section(renderPage(withCard({ vram_temperature_c: null })), "gauge-vram-temperature");
  const gaugeHtml = html.slice(0, html.indexOf("</div>"));
  assert.doesNotMatch(gaugeHtml, /°C/);
  assert.match(gaugeHtml, /data-level="none"/);
  assert.match(gaugeHtml, /not reported/);
});

test("an older install that leaves out the VRAM temperature still renders, with that gauge not reported", () => {
  const { vram_temperature_c: _, ...card } = readings.cards[0];
  const html = section(renderPage({ ...readings, cards: [card] }), "gauge-vram-temperature");
  const gaugeHtml = html.slice(0, html.indexOf("</div>"));
  assert.doesNotMatch(gaugeHtml, /°C/);
  assert.match(gaugeHtml, /not reported/);
});

test("each Card column shows power draw against its Power limit, and SM and memory clocks", () => {
  const html = renderPage(readings);
  const second = html.slice(html.lastIndexOf('data-testid="card-column"'));
  assert.match(section(second, "card-power"), /Power[\s\S]*?180 \/ 180 W/);
  assert.match(section(second, "card-clocks"), /SM[\s\S]*?1290 MHz[\s\S]*?Memory[\s\S]*?877 MHz/);
});

const bootNote = (card: Partial<CardReading>): string | undefined =>
  section(renderPage(withCard(card)), "card-power").split('data-testid="card-clocks"')[0]
    .match(/data-testid="boot-power-limit-note"[^>]*>([^<]*)</)?.[1];

test("a Card whose live Power limit differs from its Boot power limit says what it returns to after reboot", () => {
  assert.equal(bootNote({ power_limit_watts: 220, boot_power_limit_watts: 250 }), "returns to 250 W after reboot");
});

test("no reboot note when live and Boot power limits match, or the Boot power limit is unknown", () => {
  assert.equal(bootNote({ power_limit_watts: 180, boot_power_limit_watts: 180 }), undefined);
  assert.equal(bootNote({ power_limit_watts: 180.0, boot_power_limit_watts: 180.4 }), undefined);
  assert.equal(bootNote({ power_limit_watts: 220, boot_power_limit_watts: null }), undefined);
});

test("each Card column has a Power limit button when the app can change Power limits", () => {
  const html = renderPage(readings);
  assert.equal(html.match(/data-power-limit-card=/g)?.length, 2);
});

test("a read-only app shows no Power limit button and no Boot power limit note, but still shows power", () => {
  const html = renderPage({ ...withCard({ power_limit_watts: 220, boot_power_limit_watts: 250 }), read_only: true });
  assert.doesNotMatch(html, /data-power-limit-card=/);
  assert.doesNotMatch(html, /Power limit<\/button>/);
  assert.doesNotMatch(html, /boot-power-limit-note/);
  assert.match(section(html, "card-power"), /Power[\s\S]*?121 \/ 220 W/);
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

const proc = (pid: number, name: string, vramGib: number, compute: number | null, extra: Partial<GpuProcessReading> = {}): GpuProcessReading => ({
  pid,
  name,
  command_line: `${name} --serve`,
  user: "nathan",
  vram_used_bytes: vramGib * GIB,
  compute_percent: compute,
  ...extra,
});

const withProcesses = (card0: GpuProcessReading[], card1: GpuProcessReading[]): Readings => ({
  ...readings,
  cards: [
    { ...readings.cards[0], processes: card0 },
    { ...readings.cards[1], processes: card1 },
  ],
});

function columns(html: string): string[] {
  return html.split('data-testid="card-column"').slice(1);
}

function processRows(column: string): string[] {
  return column.split('data-testid="process-row"').slice(1);
}

test("each Card column lists only its own GPU Processes under PID, Process, User, VRAM, Compute", () => {
  const html = renderPage(withProcesses([proc(101, "train", 6, 50)], [proc(202, "ollama", 4, 9, { user: "ollama" })]));
  const [first, second] = columns(html);
  const headers = [...first.matchAll(/<th(?:\s[^>]*)?>([^<]*)/g)].map((m) => m[1].trim());
  assert.deepEqual(headers, ["PID", "Process", "User", "VRAM", "Compute"]);
  assert.equal(processRows(first).length, 1);
  assert.match(processRows(first)[0], /101[\s\S]*train[\s\S]*nathan[\s\S]*6\.0 GB[\s\S]*50%/);
  assert.doesNotMatch(first, /ollama/);
  assert.match(processRows(second)[0], /202[\s\S]*ollama[\s\S]*ollama[\s\S]*4\.0 GB[\s\S]*9%/);
});

test("a Card with no GPU Processes says so", () => {
  const [, second] = columns(renderPage(withProcesses([proc(101, "train", 6, 50)], [])));
  assert.match(second, /data-testid="no-processes"[^>]*>No GPU Processes are using this Card/);
  assert.equal(processRows(second).length, 0);
});

test("the full command line appears on hover, and process names and command lines are escaped", () => {
  const evil = proc(7, "<i>x</i>", 1, 5, { command_line: `run "<script>" & more`, user: "<u>" });
  const [first] = columns(renderPage(withProcesses([evil], [])));
  const row = processRows(first)[0];
  assert.match(row, /title="run &quot;&lt;script&gt;&quot; &amp; more"/);
  assert.match(row, /&lt;i&gt;x&lt;\/i&gt;/);
  assert.match(row, /&lt;u&gt;/);
  assert.doesNotMatch(row, /<script>|<i>x|<u>/);
});

test("compute shows n/a when NVIDIA reported nothing for that second", () => {
  const [first] = columns(renderPage(withProcesses([proc(7, "jupyter", 1, null)], [])));
  assert.match(processRows(first)[0], />n\/a</);
});

const pidOrder = (column: string): number[] => processRows(column).map((row) => Number(row.match(/<td[^>]*>(\d+)</)![1]));

const sortable = withProcesses(
  [proc(30, "beta", 2, null, { user: "ann" }), proc(10, "alpha", 8, 40, { user: "zed" }), proc(20, "Gamma", 5, 7, { user: "bob" })],
  [],
);

test("GPU Processes are listed by VRAM, largest first, until a header is clicked", () => {
  const [first] = columns(renderPage(sortable));
  assert.deepEqual(pidOrder(first), [10, 20, 30]);
  assert.match(first, /<th[^>]*data-sort="vram"[^>]*aria-sort="descending"/);
});

test("the chosen sort orders every column by that header", () => {
  const order = (key: ProcessSortKey, descending: boolean) => pidOrder(columns(renderPage(sortable, { sort: { key, descending } }))[0]);
  assert.deepEqual(order("pid", false), [10, 20, 30]);
  assert.deepEqual(order("pid", true), [30, 20, 10]);
  assert.deepEqual(order("name", false), [10, 30, 20]);
  assert.deepEqual(order("user", false), [30, 20, 10]);
  // n/a counts as less than any reported compute %.
  assert.deepEqual(order("compute", true), [10, 20, 30]);
  assert.deepEqual(order("compute", false), [30, 20, 10]);
});

test("every header names the key it sorts by", () => {
  const [first] = columns(renderPage(sortable));
  const keys = [...first.matchAll(/data-sort="(\w+)"/g)].map((m) => m[1]);
  assert.deepEqual(keys, ["pid", "name", "user", "vram", "compute"]);
});

test("clicking a header sorts by it; clicking it again reverses the order", () => {
  const byName = nextSort(DEFAULT_PROCESS_SORT, "name");
  assert.deepEqual(byName, { key: "name", descending: false });
  assert.deepEqual(nextSort(byName, "name"), { key: "name", descending: true });
  assert.deepEqual(nextSort(byName, "vram"), { key: "vram", descending: true });
  assert.deepEqual(nextSort({ key: "vram", descending: true }, "vram"), { key: "vram", descending: false });
});

test("a GPU Process on both Cards appears in both columns, each with its own VRAM", () => {
  const html = renderPage(withProcesses([proc(39110, "vllm", 3, 20)], [proc(39110, "vllm", 14, 24)]));
  const [first, second] = columns(html);
  assert.match(processRows(first)[0], /39110[\s\S]*vllm[\s\S]*3\.0 GB/);
  assert.match(processRows(second)[0], /39110[\s\S]*vllm[\s\S]*14\.0 GB/);
});
