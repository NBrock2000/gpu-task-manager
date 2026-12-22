// Other Machines: the page's browser fetches each one's readings and history straight from
// its own install (the server it was served from can't reach them). A Machine that doesn't
// answer shrinks to one dimmed "not connected" line and comes back by itself when it does.

import { EMPTY_HISTORY, latestTime, mergeHistory, type History } from "./history.ts";
import { startPolling } from "./poll.ts";
import type { FetchLike } from "./powerApi.ts";
import type { OtherMachine, Readings } from "./readings.ts";
import { escapeHtml, renderPage, type RenderOptions } from "./render.ts";

// A fetch that hasn't answered by then counts as not connected (an absent pod can hang).
export const OTHER_MACHINE_TIMEOUT_MS = 5000;

export type OtherMachineView = {
  machine: OtherMachine;
  connected: boolean;
  // The latest readings while connected.
  readings?: Readings;
  history: History;
};

export type WatchOptions = {
  fetch: FetchLike;
  onChange: (view: OtherMachineView) => void;
  intervalMs?: number;
  timeoutMs?: number;
};

export function notConnected(machine: OtherMachine): OtherMachineView {
  return { machine, connected: false, history: EMPTY_HISTORY };
}

// Poll `machine` like the main one; `onChange` gets a fresh view after every attempt.
export function watchOtherMachine(
  machine: OtherMachine,
  { fetch, onChange, intervalMs, timeoutMs = OTHER_MACHINE_TIMEOUT_MS }: WatchOptions,
): () => void {
  // The server already strips any trailing slash from the address.
  const base = machine.address;
  let history = EMPTY_HISTORY;

  const getJson = async <T>(path: string, signal: AbortSignal): Promise<T> => {
    const response = await fetch(`${base}/${path}`, { cache: "no-store", signal });
    if (!response.ok) throw new Error(`${machine.name} answered ${response.status}`);
    return (await response.json()) as T;
  };

  const fetchReadings = async (): Promise<{ readings: Readings; update: History }> => {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), timeoutMs);
    try {
      const since = latestTime(history);
      const [readings, update] = await Promise.all([
        getJson<Readings>("api/readings", abort.signal),
        getJson<History>(since === undefined ? "api/history" : `api/history?since=${since}`, abort.signal),
      ]);
      return { readings, update };
    } finally {
      clearTimeout(timer);
    }
  };

  return startPolling({
    fetchReadings,
    intervalMs,
    onReadings: ({ readings, update }) => {
      history = mergeHistory(history, update);
      onChange({ machine, connected: true, readings, history });
    },
    onError: () => {
      // Start the history afresh when it comes back: it may be a new pod with its own clock.
      history = EMPTY_HISTORY;
      onChange(notConnected(machine));
    },
  });
}

// The Machine's own named section, or one dimmed line while it can't be reached.
// Never a Power limit setter: the page's setter only talks to the Machine it was served from.
// No temperature gauges either: other Machines are there to show how busy their Cards are.
export function renderOtherMachine(view: OtherMachineView, options: RenderOptions = {}): string {
  const name = escapeHtml(view.machine.name);
  if (!view.connected || !view.readings) {
    return `<p class="muted other-machine-offline" data-testid="other-machine-not-connected">${name}: not connected</p>`;
  }
  return `<section class="other-machine" data-testid="other-machine">
    <h2 class="machine-name">${name}</h2>
    ${renderPage(view.readings, { ...options, history: view.history, powerSetterCard: undefined, readOnly: true, temperatures: false })}
  </section>`;
}
