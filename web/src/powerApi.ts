// Talks to the server about Power limits: POST api/power-limit and GET api/power-unlock.
// The unlock cookie is HttpOnly, so the page asks the server whether it is unlocked.

export type FetchLike = (
  url: string,
  init?: RequestInit,
) => Promise<{ ok: boolean; status: number; json: () => Promise<unknown> }>;

export type PowerLimitRequest = { card: number; watts: number; password?: string };

export type SetPowerLimitResult =
  // bootPowerLimitProblem: the live Power limit was set but the Boot power limit was not saved, and why.
  | { ok: true; powerLimitWatts: number; bootPowerLimitProblem?: string }
  // passwordRefused: the password was missing or wrong (clear the field and ask again).
  | { ok: false; error: string; unlocked: boolean; passwordRefused: boolean };

type ServerAnswer = {
  power_limit_watts?: number;
  boot_power_limit_saved?: boolean;
  boot_power_limit_problem?: string | null;
  error?: string;
  unlocked?: boolean;
};

export async function setPowerLimit(fetchFn: FetchLike, request: PowerLimitRequest): Promise<SetPowerLimitResult> {
  let response: Awaited<ReturnType<FetchLike>>;
  let answer: ServerAnswer = {};
  try {
    response = await fetchFn("api/power-limit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
      cache: "no-store",
    });
    answer = ((await response.json().catch(() => ({}))) ?? {}) as ServerAnswer;
  } catch {
    return {
      ok: false,
      error: "Can't reach the server; the Power limit was not changed.",
      unlocked: false,
      passwordRefused: false,
    };
  }
  if (response.ok) {
    const powerLimitWatts = answer.power_limit_watts ?? request.watts;
    if (answer.boot_power_limit_saved !== false) return { ok: true, powerLimitWatts };
    const bootPowerLimitProblem =
      answer.boot_power_limit_problem || `Card ${request.card}'s Boot power limit was not saved.`;
    return { ok: true, powerLimitWatts, bootPowerLimitProblem };
  }
  return {
    ok: false,
    error: answer.error ?? `The server answered ${response.status}; the Power limit was not changed.`,
    unlocked: answer.unlocked === true,
    passwordRefused: response.status === 401,
  };
}

export async function fetchPowerUnlocked(fetchFn: FetchLike): Promise<boolean> {
  try {
    const response = await fetchFn("api/power-unlock", { cache: "no-store" });
    if (!response.ok) return false;
    return ((await response.json()) as { unlocked?: boolean }).unlocked === true;
  } catch {
    return false;
  }
}
