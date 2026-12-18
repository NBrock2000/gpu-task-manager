import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchPowerUnlocked, setPowerLimit, type FetchLike } from "../src/powerApi.ts";

type Call = { url: string; init?: RequestInit };

function fakeFetch(status: number, body: unknown, calls: Call[] = []): FetchLike {
  return async (url, init) => {
    calls.push({ url, init });
    return { ok: status >= 200 && status < 300, status, json: async () => body };
  };
}

test("sets a Power limit by posting JSON with the password", async () => {
  const calls: Call[] = [];
  const result = await setPowerLimit(fakeFetch(200, { card: 1, power_limit_watts: 250, unlocked: true }, calls), {
    card: 1,
    watts: 250,
    password: "pw",
  });

  assert.deepEqual(result, { ok: true, powerLimitWatts: 250 });
  assert.equal(calls[0].url, "api/power-limit");
  assert.equal(calls[0].init?.method, "POST");
  assert.deepEqual(new Headers(calls[0].init?.headers).get("Content-Type"), "application/json");
  assert.deepEqual(JSON.parse(String(calls[0].init?.body)), { card: 1, watts: 250, password: "pw" });
});

test("a change whose Boot power limit was not saved passes on why", async () => {
  const problem = "Card 1 is now at 250 W, but its Boot power limit was not saved because the file does not exist.";
  const result = await setPowerLimit(
    fakeFetch(200, { power_limit_watts: 250, boot_power_limit_saved: false, boot_power_limit_problem: problem }),
    { card: 1, watts: 250 },
  );
  assert.deepEqual(result, { ok: true, powerLimitWatts: 250, bootPowerLimitProblem: problem });
});

test("leaves the password out when the browser is unlocked", async () => {
  const calls: Call[] = [];
  await setPowerLimit(fakeFetch(200, { power_limit_watts: 200 }, calls), { card: 0, watts: 200 });
  assert.deepEqual(JSON.parse(String(calls[0].init?.body)), { card: 0, watts: 200 });
});

test("a refused change passes on the server's reason and whether the browser is unlocked", async () => {
  const result = await setPowerLimit(
    fakeFetch(401, { error: "Wrong power password. The Power limit was not changed.", unlocked: false }),
    { card: 0, watts: 200, password: "x" },
  );
  assert.deepEqual(result, {
    ok: false,
    error: "Wrong power password. The Power limit was not changed.",
    unlocked: false,
    passwordRefused: true,
  });
});

test("a range refusal is not a password problem", async () => {
  const result = await setPowerLimit(fakeFetch(422, { error: "between 150 and 300 W", unlocked: true }), { card: 0, watts: 400 });
  assert.equal(result.ok, false);
  assert.equal(!result.ok && result.passwordRefused, false);
  assert.equal(!result.ok && result.unlocked, true);
});

test("an unreachable server says the Power limit was not changed", async () => {
  const failing: FetchLike = async () => {
    throw new TypeError("Failed to fetch");
  };
  const result = await setPowerLimit(failing, { card: 0, watts: 200 });
  assert.equal(result.ok, false);
  assert.match(!result.ok ? result.error : "", /Can't reach the server.*not changed/);
});

test("asks the server whether this browser is unlocked", async () => {
  assert.equal(await fetchPowerUnlocked(fakeFetch(200, { unlocked: true, seconds_left: 30 })), true);
  assert.equal(await fetchPowerUnlocked(fakeFetch(200, { unlocked: false, seconds_left: 0 })), false);
  assert.equal(await fetchPowerUnlocked(fakeFetch(500, {})), false);
});
