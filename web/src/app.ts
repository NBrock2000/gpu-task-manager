// Page entry point: poll the server and redraw. Logic lives in render.ts and poll.ts.

import { startPolling } from "./poll.ts";
import type { Readings } from "./readings.ts";
import { renderPage } from "./render.ts";

const root = document.getElementById("readings")!;
const status = document.getElementById("status")!;

async function fetchReadings(): Promise<Readings> {
  const response = await fetch("api/readings", { cache: "no-store" });
  if (!response.ok) throw new Error(`Server answered ${response.status}`);
  return (await response.json()) as Readings;
}

startPolling({
  fetchReadings,
  onReadings: (readings) => {
    root.innerHTML = renderPage(readings);
    status.hidden = true;
  },
  onError: () => {
    status.textContent = "Can't reach the server; showing the last readings.";
    status.hidden = false;
  },
});
