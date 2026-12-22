// Page entry point: poll the server (and any other Machines) and redraw. Logic lives in
// render.ts, history.ts, poll.ts, otherMachines.ts, powerSetter.ts and powerApi.ts.

import { EMPTY_HISTORY, latestTime, mergeHistory } from "./history.ts";
import type { History } from "./history.ts";
import { notConnected, renderOtherMachine, watchOtherMachine, type OtherMachineView } from "./otherMachines.ts";
import { startPolling } from "./poll.ts";
import { fetchPowerUnlocked, setPowerLimit } from "./powerApi.ts";
import { openPowerSetter, powerSetterChanged, renderPowerSetter, type PowerSetterState } from "./powerSetter.ts";
import type { OtherMachine, Readings } from "./readings.ts";
import { DEFAULT_PROCESS_SORT, nextSort, renderPage, type ProcessSort, type ProcessSortKey } from "./render.ts";

const root = document.getElementById("readings")!;
const status = document.getElementById("status")!;
// The Power limit setter lives in its own <dialog>, outside `root`, so the
// once-a-second redraw never replaces a slider being dragged or a password being typed.
const dialog = document.getElementById("power-setter") as HTMLDialogElement;

// Lives here, outside the pure render, so it survives the once-a-second redraw.
let processSort: ProcessSort = DEFAULT_PROCESS_SORT;
let latest: Readings | undefined;
// The page's copy of the server's history: the whole hour on the first fetch, then only
// samples newer than the last one it has.
let history: History = EMPTY_HISTORY;
let setter: PowerSetterState | undefined;
// One view per other Machine named by the server, in its order; undefined until it names them.
let otherMachines: OtherMachineView[] | undefined;

function draw(): void {
  if (!latest) return;
  const others = (otherMachines ?? []).map((view) => renderOtherMachine(view, { sort: processSort })).join("");
  root.innerHTML = renderPage(latest, { sort: processSort, history, powerSetterCard: setter?.card }) + others;
}

// Start watching the other Machines the server names, once; a config change needs a restart anyway.
function watchOtherMachines(machines: OtherMachine[]): void {
  if (otherMachines) return;
  const views = machines.map(notConnected);
  otherMachines = views;
  machines.forEach((machine, i) =>
    watchOtherMachine(machine, {
      fetch,
      onChange: (view) => {
        views[i] = view;
        draw();
      },
    }),
  );
}

// Redraw the setter from its state. Only on open, apply and answer; never on a reading.
function drawSetter({ keepPassword }: { keepPassword: boolean }): void {
  if (!setter) return;
  const typed = dialog.querySelector<HTMLInputElement>('input[name="password"]')?.value ?? "";
  dialog.innerHTML = renderPowerSetter(setter);
  const password = dialog.querySelector<HTMLInputElement>('input[name="password"]');
  if (password && keepPassword) password.value = typed;
  if (password && !password.value) password.focus();
  else if (!dialog.contains(document.activeElement)) dialog.querySelector<HTMLInputElement>('input[type="range"]')?.focus();
}

function closeSetter(): void {
  setter = undefined;
  if (dialog.open) dialog.close();
  dialog.innerHTML = "";
  draw();
}

async function openSetter(cardIndex: number): Promise<void> {
  const card = latest?.cards.find((c) => c.index === cardIndex);
  if (!card) return;
  const unlocked = await fetchPowerUnlocked(fetch);
  setter = openPowerSetter(card, unlocked);
  dialog.innerHTML = "";
  drawSetter({ keepPassword: false });
  if (!dialog.open) dialog.showModal();
  draw();
}

async function applySetter(): Promise<void> {
  if (!setter || setter.busy) return;
  const password = dialog.querySelector<HTMLInputElement>('input[name="password"]')?.value;
  if (!setter.unlocked && !password) {
    setter = { ...setter, error: "Enter the power password to change a Power limit." };
    drawSetter({ keepPassword: true });
    return;
  }
  setter = { ...setter, busy: true, error: undefined };
  drawSetter({ keepPassword: true });
  const result = await setPowerLimit(fetch, {
    card: setter.card,
    watts: setter.watts,
    ...(setter.unlocked ? {} : { password }),
  });
  if (!setter) return; // closed while waiting
  if (result.ok && result.bootPowerLimitProblem) {
    // The live change worked; stay open to say why it won't survive a reboot.
    setter = powerSetterChanged(setter, result.powerLimitWatts, result.bootPowerLimitProblem);
    drawSetter({ keepPassword: false });
    return;
  }
  if (result.ok) {
    closeSetter();
    return;
  }
  setter = { ...setter, busy: false, error: result.error, unlocked: result.unlocked };
  drawSetter({ keepPassword: !result.passwordRefused });
}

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

root.addEventListener("click", (event) => {
  const target = event.target as Element;
  const powerButton = target.closest<HTMLElement>("[data-power-limit-card]");
  if (powerButton) {
    void openSetter(Number(powerButton.dataset.powerLimitCard));
    return;
  }
  const header = target.closest<HTMLElement>("[data-sort]");
  if (!header) return;
  processSort = nextSort(processSort, header.dataset.sort as ProcessSortKey);
  draw();
});

dialog.addEventListener("input", (event) => {
  const input = event.target as HTMLInputElement;
  if (!setter || input.name !== "watts") return;
  // Update the number in place; redrawing would interrupt the drag.
  setter = { ...setter, watts: Number(input.value) };
  const output = dialog.querySelector("output");
  if (output) output.textContent = `${setter.watts} W`;
});

dialog.addEventListener("submit", (event) => {
  event.preventDefault();
  void applySetter();
});

dialog.addEventListener("click", (event) => {
  const target = event.target as Element;
  if (target.closest('[data-power-setter="cancel"]')) closeSetter();
});

// Escape closes the dialog natively; keep the state in step.
dialog.addEventListener("close", () => {
  if (setter) closeSetter();
});

startPolling({
  fetchReadings,
  onReadings: ({ readings, update }) => {
    latest = readings;
    history = mergeHistory(history, update);
    watchOtherMachines(readings.other_machines ?? []);
    draw();
    status.hidden = true;
  },
  onError: () => {
    status.textContent = "Can't reach the server; showing the last readings.";
    status.hidden = false;
  },
});
