// Shape of GET /api/history, plus pure helpers for keeping the page's copy current.
// Mirrors History.to_json in gpu_task_manager/history.py; keep them in step.
// Times are the server's clock (Unix seconds), so the page never mixes in its own.
// Before the first fetch: no samples yet, and the server's one-hour window.
export const EMPTY_HISTORY = { window_seconds: 3600, times: [], cards: [] };
export function latestTime(history) {
    return history.times.at(-1);
}
// Append `update` (samples newer than `current`'s) and drop anything older than the window.
export function mergeHistory(current, update) {
    const times = [...current.times, ...update.times];
    const newest = times.at(-1);
    const keepFrom = newest === undefined ? 0 : times.findIndex((time) => time > newest - update.window_seconds);
    const seriesFor = (history, index) => history.cards.find((card) => card.index === index)?.utilization_percent ?? [];
    const indexes = [...new Set([...current.cards, ...update.cards].map((card) => card.index))];
    return {
        window_seconds: update.window_seconds,
        times: times.slice(keepFrom),
        cards: indexes.map((index) => ({
            index,
            utilization_percent: [...seriesFor(current, index), ...seriesFor(update, index)].slice(keepFrom),
        })),
    };
}
export function utilizationSeries(history, cardIndex) {
    const values = history.cards.find((card) => card.index === cardIndex)?.utilization_percent ?? [];
    return values.map((percent, i) => ({ time: history.times[i], percent }));
}
