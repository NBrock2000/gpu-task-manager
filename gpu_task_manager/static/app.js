// Page entry point: poll the server and redraw. Logic lives in render.ts, history.ts and poll.ts.
import { latestTime, mergeHistory } from "./history.js";
import { startPolling } from "./poll.js";
import { DEFAULT_PROCESS_SORT, nextSort, renderPage } from "./render.js";
const root = document.getElementById("readings");
const status = document.getElementById("status");
// Lives here, outside the pure render, so it survives the once-a-second redraw.
let processSort = DEFAULT_PROCESS_SORT;
let latest;
// The page's copy of the server's history: the whole hour on the first fetch, then only
// samples newer than the last one it has.
let history = { window_seconds: 3600, times: [], cards: [] };
function draw() {
    if (latest)
        root.innerHTML = renderPage(latest, { sort: processSort, history });
}
async function getJson(url) {
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok)
        throw new Error(`Server answered ${response.status}`);
    return (await response.json());
}
async function fetchReadings() {
    const since = latestTime(history);
    const [readings, update] = await Promise.all([
        getJson("api/readings"),
        getJson(since === undefined ? "api/history" : `api/history?since=${since}`),
    ]);
    return { readings, update };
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
    onReadings: ({ readings, update }) => {
        latest = readings;
        history = mergeHistory(history, update);
        draw();
        status.hidden = true;
    },
    onError: () => {
        status.textContent = "Can't reach the server; showing the last readings.";
        status.hidden = false;
    },
});
