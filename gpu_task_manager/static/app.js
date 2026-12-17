// Page entry point: poll the server and redraw. Logic lives in render.ts and poll.ts.
import { startPolling } from "./poll.js";
import { DEFAULT_PROCESS_SORT, nextSort, renderPage } from "./render.js";
const root = document.getElementById("readings");
const status = document.getElementById("status");
// Lives here, outside the pure render, so it survives the once-a-second redraw.
let processSort = DEFAULT_PROCESS_SORT;
let latest;
function draw() {
    if (latest)
        root.innerHTML = renderPage(latest, processSort);
}
async function fetchReadings() {
    const response = await fetch("api/readings", { cache: "no-store" });
    if (!response.ok)
        throw new Error(`Server answered ${response.status}`);
    return (await response.json());
}
root.addEventListener("click", (event) => {
    const header = event.target.closest("[data-sort]");
    if (!header)
        return;
    processSort = nextSort(processSort, header.dataset.sort);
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
