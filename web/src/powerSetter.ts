// The Power limit setter: a dialog with a slider over one Card's own supported range.
// Pure: state in, HTML out. app.ts keeps the state and puts the HTML in a <dialog>
// outside the once-a-second redraw, so the redraw never touches a slider being dragged
// or a password being typed.

import type { CardReading } from "./readings.ts";
import { escapeHtml } from "./render.ts";

// How long a browser stays unlocked after the power password. Mirrors UNLOCK_SECONDS
// in gpu_task_manager/power.py (15 * 60); keep them in step.
export const UNLOCK_MINUTES = 15;

export type PowerSetterState = {
  card: number;
  // Whole watts inside the Card's reported range.
  min: number;
  max: number;
  // The Card's live Power limit when the setter opened, and the slider's value.
  current: number;
  watts: number;
  // Whether this browser already gave the power password in the last UNLOCK_MINUTES.
  unlocked: boolean;
  busy: boolean;
  error?: string;
  // Set after a change that applied live but whose Boot power limit was not saved.
  bootPowerLimitProblem?: string;
};

// The live Power limit is now `watts`; the setter stays open only to show `bootPowerLimitProblem`.
export function powerSetterChanged(state: PowerSetterState, watts: number, bootPowerLimitProblem: string): PowerSetterState {
  return { ...state, current: watts, watts, unlocked: true, busy: false, error: undefined, bootPowerLimitProblem };
}

export function openPowerSetter(card: CardReading, unlocked: boolean): PowerSetterState {
  const min = Math.ceil(card.power_limit_min_watts);
  const max = Math.floor(card.power_limit_max_watts);
  const current = Math.round(card.power_limit_watts);
  return { card: card.index, min, max, current, watts: Math.min(max, Math.max(min, current)), unlocked, busy: false };
}

export function renderPowerSetter(state: PowerSetterState): string {
  const password = state.unlocked
    ? `<p class="note">This browser is unlocked for Power limit changes for up to ${UNLOCK_MINUTES} minutes.</p>`
    : `<label class="field">Power password
      <input type="password" name="password" autocomplete="current-password" required data-testid="power-setter-password">
    </label>`;
  const error = state.error
    ? `<p class="error" role="alert" data-testid="power-setter-error">${escapeHtml(state.error)}</p>`
    : "";
  const bootProblem = state.bootPowerLimitProblem
    ? `<p class="warning" role="alert" data-testid="power-setter-boot-problem">${escapeHtml(state.bootPowerLimitProblem)}</p>`
    : "";
  return `<form class="power-setter" data-testid="power-setter" novalidate>
    <h2>Card ${state.card} Power limit</h2>
    <p class="muted">Now <span class="num">${state.current} W</span>. Card ${state.card} supports ${state.min}–${state.max} W.</p>
    <label class="field" for="power-limit-watts">New Power limit
      <output for="power-limit-watts" class="num" data-testid="power-setter-watts">${state.watts} W</output></label>
    <input type="range" id="power-limit-watts" name="watts" min="${state.min}" max="${state.max}" step="1" value="${state.watts}">
    <div class="range-ends num muted"><span>${state.min} W</span><span>${state.max} W</span></div>
    ${password}
    ${error}
    ${bootProblem}
    <div class="actions">
      <button type="button" data-power-setter="cancel">${state.bootPowerLimitProblem ? "Close" : "Cancel"}</button>
      <button type="submit"${state.busy ? " disabled" : ""}>${state.busy ? "Setting…" : "Set Power limit"}</button>
    </div>
  </form>`;
}
