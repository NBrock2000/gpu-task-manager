// Fetch readings now, then again a second after each fetch settles.
// Waiting for the previous fetch means a slow server never piles up requests.
export const POLL_INTERVAL_MS = 1000;
export function startPolling({ fetchReadings, onReadings, onError, intervalMs = POLL_INTERVAL_MS }) {
    let stopped = false;
    let timer;
    const tick = async () => {
        try {
            const readings = await fetchReadings();
            if (!stopped)
                onReadings(readings);
        }
        catch (error) {
            if (!stopped)
                onError(error);
        }
        if (!stopped)
            timer = setTimeout(tick, intervalMs);
    };
    void tick();
    return () => {
        stopped = true;
        clearTimeout(timer);
    };
}
