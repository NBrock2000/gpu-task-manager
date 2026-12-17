// Turns one Readings snapshot into the page's HTML. Pure: no DOM, no fetch.
const GIB = 1024 ** 3;
const gb = (bytes) => (bytes / GIB).toFixed(1);
const pct = (part, whole) => (whole > 0 ? (part / whole) * 100 : 0);
// Up to 4 decimals, trailing zeros dropped: 12.5, 37.5, 33.3333.
const cssPct = (value) => `${Number(value.toFixed(4))}%`;
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
// Card 0 and 1 have their own colors; any further Cards cycle through them.
const cardColor = (index) => `var(--card${index % 2})`;
const escapeHtml = (text) => text.replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
function gauge(testId, percent, color, value, label) {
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
function topStrip(readings) {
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
        .map((card) => `<span data-testid="vram-share-${card.index}" style="width:${cssPct(pct(card.vram_used_bytes, vramTotal))};background:${cardColor(card.index)}" title="Card ${card.index}: ${gb(card.vram_used_bytes)} GB"></span>`)
        .join("")}</div>
      <div class="legend">${readings.cards
        .map((card) => `<span><i class="dot" style="background:${cardColor(card.index)}"></i>Card ${card.index} <span class="num muted">${gb(card.vram_used_bytes)} GB</span></span>`)
        .join("")}</div>
    </div>
  </section>`;
}
function cardColumn(card) {
    const color = cardColor(card.index);
    return `<section class="panel card-column" data-testid="card-column" style="--card:${color}">
    <header class="card-head"><h2>Card ${card.index}</h2>
      <span class="muted">${escapeHtml(card.name)}</span></header>
    <div class="gauges">
      ${gauge("gauge-utilization", card.utilization_percent, color, `${card.utilization_percent}%`, "Utilization")}
      ${gauge("gauge-vram", pct(card.vram_used_bytes, card.vram_total_bytes), color, gb(card.vram_used_bytes), `VRAM GB of ${Math.round(card.vram_total_bytes / GIB)}`)}
    </div>
  </section>`;
}
export function renderPage(readings) {
    return `${topStrip(readings)}
  <div class="card-columns">${readings.cards.map(cardColumn).join("")}</div>`;
}
