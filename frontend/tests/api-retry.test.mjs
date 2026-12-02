/**
 * One stalled API request must not fail a twenty-minute build, and the retry
 * must never reach a reader's request or repeat a write.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

import {
  ATTEMPT_TIMEOUT_MS,
  RETRY_DELAYS_MS,
  isNextBailout,
  isTransient,
  withRetries,
} from "../src/lib/api-retry.ts";

const read = (file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
const always = () => true;

/** An attempt that fails `failures` times and then answers. */
function flaky(failures, answer = "ok") {
  const state = { calls: 0 };
  const attempt = async () => {
    state.calls += 1;
    if (state.calls <= failures) throw new Error(`stall ${state.calls}`);
    return answer;
  };
  return { state, attempt };
}

test("a stall that clears is retried, and the answer comes back", async () => {
  const { state, attempt } = flaky(1);
  const waits = [];
  const result = await withRetries(attempt, {
    retryable: always,
    sleep: async (ms) => waits.push(ms),
  });
  assert.equal(result, "ok");
  assert.equal(state.calls, 2);
  assert.deepEqual(waits, [1_000]);
});

test("three attempts, with the waits in between, and then the last error", async () => {
  const { state, attempt } = flaky(99);
  const waits = [];
  await assert.rejects(
    withRetries(attempt, { retryable: always, sleep: async (ms) => waits.push(ms) }),
    /stall 3/,
  );
  assert.equal(state.calls, 3);
  assert.deepEqual(waits, [1_000, 3_000]);
});

test("a failure a second try would only repeat is not retried", async () => {
  const { state, attempt } = flaky(99);
  await assert.rejects(
    withRetries(attempt, { retryable: () => false, sleep: async () => {} }),
    /stall 1/,
  );
  assert.equal(state.calls, 1);
});

test("nothing answering and a restarting gateway are transient; a real answer is not", () => {
  for (const status of [0, 502, 503, 504]) assert.equal(isTransient(status), true, String(status));
  for (const status of [400, 401, 404, 409, 422, 429, 500]) {
    assert.equal(isTransient(status), false, String(status));
  }
});

test("the worst case fits inside the 60 seconds Next gives one page", () => {
  const attempts = RETRY_DELAYS_MS.length + 1;
  const worst = attempts * ATTEMPT_TIMEOUT_MS + RETRY_DELAYS_MS.reduce((a, b) => a + b, 0);
  assert.ok(worst < 60_000, `${worst} ms would outlast staticPageGenerationTimeout`);
});

test("a retry is reported before its wait, and a recovery once", async () => {
  const { attempt } = flaky(2);
  const retries = [];
  const recovered = [];
  await withRetries(attempt, {
    retryable: always,
    sleep: async () => {},
    onRetry: (n, error, waitMs) => retries.push([n, error.message, waitMs]),
    onRecovered: (n) => recovered.push(n),
  });
  assert.deepEqual(retries, [
    [1, "stall 1", 1_000],
    [2, "stall 2", 3_000],
  ]);
  assert.deepEqual(recovered, [2]);
});

test("nothing is reported for an answer on the first try, or for a give-up", async () => {
  const events = [];
  const report = {
    onRetry: () => events.push("retry"),
    onRecovered: () => events.push("recovered"),
  };
  await withRetries(flaky(0).attempt, { retryable: always, sleep: async () => {}, ...report });
  assert.deepEqual(events, []);
  await assert.rejects(
    withRetries(flaky(99).attempt, { retryable: always, sleep: async () => {}, ...report }),
  );
  assert.deepEqual(events, ["retry", "retry"], "two retries were reported, and no recovery");
});

test("the build log names the path and the code, never the query or the URL", () => {
  const api = read("src/lib/api.ts");
  assert.match(api, /const where = path\.split\("\?"\)\[0\];/);
  assert.match(
    api,
    /\[api-retry\] GET \$\{where\} failed \(\$\{error instanceof ApiError \? error\.code : "unknown"\}\)/,
  );
  assert.equal(/\[api-retry\][^`]*\$\{url\}/.test(api), false, "the log must not print the URL");
});

test("Next's own prerender bailout is recognised, and a real failure is not", () => {
  // Built from Next's actual class, so a Next upgrade that renamed the digest
  // would fail here instead of silently bringing the wasted retries back.
  const { DynamicServerError } = createRequire(import.meta.url)(
    "next/dist/client/components/hooks-server-context.js",
  );
  assert.equal(
    isNextBailout(new DynamicServerError("no-store fetch /health /[lang]/status")),
    true,
  );
  assert.equal(isNextBailout({ digest: "DYNAMIC_SERVER_USAGE" }), true);

  const timeout = new Error("The operation was aborted due to timeout");
  timeout.name = "TimeoutError";
  for (const error of [
    timeout,
    new Error("fetch failed"),
    { digest: "OTHER" },
    null,
    undefined,
    "x",
  ]) {
    assert.equal(isNextBailout(error), false, String(error));
  }
});

test("the bailout is not retried, but the wrapped error still carries it", () => {
  const api = read("src/lib/api.ts");
  assert.match(
    api,
    /error instanceof ApiError && !isNextBailout\(error\.cause\) && isTransient\(error\.status\)/,
  );
  assert.match(api, /timedOut \? "timeout" : "network_error",\s*\{\},\s*cause,/);
  assert.match(api, /super\(message, cause === undefined \? undefined : \{ cause \}\)/);
});

test("only a GET during the build is retried, and the attempt is bounded", () => {
  const api = read("src/lib/api.ts");
  assert.match(api, /\(options\.method \?\? "GET"\) !== "GET" \|\| !isBuildPhase\(\)/);
  assert.match(
    api,
    /Math\.min\(options\.signalTimeoutMs \?\? DEFAULT_TIMEOUT_MS, ATTEMPT_TIMEOUT_MS\)/,
  );
  assert.match(api, /isTransient\(error\.status\)/);
});
