// Page entry point: poll the server and redraw. Logic lives in render.ts and poll.ts.

import { startPolling } from "./poll.ts";
import type { Readings } from "./readings.ts";
import { DEFAULT_PROCESS_SORT, nextSort, renderPage, type ProcessSort, type ProcessSortKey } from "./render.ts";

const root = document.getElementById("readings")!;
const status = document.getElementById("status")!;

// Lives here, outside the pure render, so it survives the once-a-second redraw.
let processSort: ProcessSort = DEFAULT_PROCESS_SORT;
let latest: Readings | undefined;

function draw(): void {
  if (latest) root.innerHTML = renderPage(latest, processSort);
}

async function fetchReadings(): Promise<Readings> {
  const response = await fetch("api/readings", { cache: "no-store" });
  if (!response.ok) throw new Error(`Server answered ${response.status}`);
  return (await response.json()) as Readings;
}

root.addEventListener("click", (event) => {
  const header = (event.target as Element).closest<HTMLElement>("[data-sort]");
  if (!header) return;
  processSort = nextSort(processSort, header.dataset.sort as ProcessSortKey);
  draw();
});

startPolling({
  fetchReadings,
  onReadings: (readings) => {
    latest = readings;
    draw();
    status.hidden = true;
  },
  onError: () => {
    status.textContent = "Can't reach the server; showing the last readings.";
    status.hidden = false;
  },
});
