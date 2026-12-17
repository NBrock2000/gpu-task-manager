import { test } from "node:test";
import assert from "node:assert/strict";
import { renderPage } from "../src/render.ts";
import type { Readings } from "../src/readings.ts";
import type { History } from "../src/history.ts";

const GIB = 1024 ** 3;

const readings: Readings = {
  system_memory: { used_bytes: 12.5 * GIB, total_bytes: 64 * GIB },
  cards: [
    { index: 0, name: "Tesla V100-SXM2-32GB", utilization_percent: 37, vram_used_bytes: 8 * GIB, vram_total_bytes: 32 * GIB },
    { index: 1, name: "Tesla V100-SXM2-32GB", utilization_percent: 91, vram_used_bytes: 24 * GIB, vram_total_bytes: 32 * GIB },
  ],
};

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
  const html = renderPage(readings, history);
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
  assert.equal(graphLine(section(renderPage(readings, recent), "card-column")), "M291.67,26.4L300,17.6");
});

test("a utilization graph averages samples that fall in the same pixel column", () => {
  // 12 s per pixel column: 4590 and 4600 share the right-most column.
  const busy: History = { window_seconds: 3600, times: [4590, 4600], cards: [{ index: 0, utilization_percent: [20, 80] }] };
  assert.equal(graphLine(section(renderPage(readings, busy), "card-column")), "M300,22");
});

test("before any history arrives each Card still shows an empty utilization graph", () => {
  const html = renderPage(readings);
  assert.equal(html.match(/data-testid="utilization-graph"/g)?.length, 2);
  assert.equal(graphLine(section(html, "card-column")), undefined);
});
