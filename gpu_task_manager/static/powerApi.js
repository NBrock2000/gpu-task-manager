// Talks to the server about Power limits: POST api/power-limit and GET api/power-unlock.
// The unlock cookie is HttpOnly, so the page asks the server whether it is unlocked.
export async function setPowerLimit(fetchFn, request) {
    let response;
    let answer = {};
    try {
        response = await fetchFn("api/power-limit", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(request),
            cache: "no-store",
        });
        answer = ((await response.json().catch(() => ({}))) ?? {});
    }
    catch {
        return {
            ok: false,
            error: "Can't reach the server; the Power limit was not changed.",
            unlocked: false,
            passwordRefused: false,
        };
    }
    if (response.ok) {
        const powerLimitWatts = answer.power_limit_watts ?? request.watts;
        if (answer.boot_power_limit_saved !== false)
            return { ok: true, powerLimitWatts };
        const bootPowerLimitProblem = answer.boot_power_limit_problem || `Card ${request.card}'s Boot power limit was not saved.`;
        return { ok: true, powerLimitWatts, bootPowerLimitProblem };
    }
    return {
        ok: false,
        error: answer.error ?? `The server answered ${response.status}; the Power limit was not changed.`,
        unlocked: answer.unlocked === true,
        passwordRefused: response.status === 401,
    };
}
export async function fetchPowerUnlocked(fetchFn) {
    try {
        const response = await fetchFn("api/power-unlock", { cache: "no-store" });
        if (!response.ok)
            return false;
        return (await response.json()).unlocked === true;
    }
    catch {
        return false;
    }
}
