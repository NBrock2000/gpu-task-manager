import { test } from "node:test";
import assert from "node:assert/strict";
import { renderPage } from "../src/render.ts";
import type { Readings } from "../src/readings.ts";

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
