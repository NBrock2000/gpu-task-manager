// Fetch readings now, then again a second after each fetch settles.
// Waiting for the previous fetch means a slow server never piles up requests.

export const POLL_INTERVAL_MS = 1000;

export type PollingOptions<T> = {
  fetchReadings: () => Promise<T>;
  onReadings: (readings: T) => void;
  onError: (error: unknown) => void;
  intervalMs?: number;
};

export function startPolling<T>({ fetchReadings, onReadings, onError, intervalMs = POLL_INTERVAL_MS }: PollingOptions<T>): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const tick = async (): Promise<void> => {
    try {
      const readings = await fetchReadings();
      if (!stopped) onReadings(readings);
    } catch (error) {
      if (!stopped) onError(error);
    }
    if (!stopped) timer = setTimeout(tick, intervalMs);
  };

  void tick();
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}
