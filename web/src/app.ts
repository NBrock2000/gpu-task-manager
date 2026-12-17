// Page entry point: poll the server and redraw. Logic lives in render.ts, history.ts and poll.ts.

import { latestTime, mergeHistory } from "./history.ts";
import type { History } from "./history.ts";
import { startPolling } from "./poll.ts";
import type { Readings } from "./readings.ts";
import { renderPage } from "./render.ts";

const root = document.getElementById("readings")!;
const status = document.getElementById("status")!;

// The page's copy of the server's history: the whole hour on the first fetch, then only
// samples newer than the last one it has.
let history: History = { window_seconds: 3600, times: [], cards: [] };

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error(`Server answered ${response.status}`);
  return (await response.json()) as T;
}

async function fetchReadings(): Promise<{ readings: Readings; update: History }> {
  const since = latestTime(history);
  const [readings, update] = await Promise.all([
    getJson<Readings>("api/readings"),
    getJson<History>(since === undefined ? "api/history" : `api/history?since=${since}`),
  ]);
  return { readings, update };
}

startPolling({
  fetchReadings,
  onReadings: ({ readings, update }) => {
    history = mergeHistory(history, update);
    root.innerHTML = renderPage(readings, history);
    status.hidden = true;
  },
  onError: () => {
    status.textContent = "Can't reach the server; showing the last readings.";
    status.hidden = false;
  },
});
