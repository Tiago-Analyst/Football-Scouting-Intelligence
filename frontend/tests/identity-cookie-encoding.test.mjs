/**
 * The name in the header is encoded once on the way out and decoded once on the
 * way in. Next does the encoding; encoding again before handing it over showed
 * readers "%40" for "@".
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

import { readIdentity } from "../src/lib/session-identity.ts";

const { ResponseCookies } = createRequire(import.meta.url)(
  "next/dist/compiled/@edge-runtime/cookies",
);

test("a name survives the trip through Next's cookie writer", () => {
  for (const name of ["someone@example.test", "João Conceição", "a; b = c %"]) {
    const headers = new Headers();
    new ResponseCookies(headers).set({ name: "fri_user", value: name });
    globalThis.document = { cookie: headers.get("set-cookie").split(";")[0] };
    assert.equal(readIdentity(), name);
  }
  delete globalThis.document;
});

test("the writer hands Next the name as it is", () => {
  const source = readFileSync(new URL("../src/lib/auth.ts", import.meta.url), "utf8");
  assert.doesNotMatch(source, /encodeURIComponent\(/);
});
