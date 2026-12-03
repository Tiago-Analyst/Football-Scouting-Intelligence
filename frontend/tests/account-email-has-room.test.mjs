/**
 * The account page gives a long email the whole card width on a phone.
 *
 * Beside its label the value column measured ~155px at 375px, so an address
 * of 25 characters broke mid-word ("…gmail." / "com"). Below `sm` the details
 * list is now one column (label above value); from `sm` up it keeps the
 * two-column layout.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const page = readFileSync(new URL("../src/app/[lang]/account/page.tsx", import.meta.url), "utf8");

test("the details list is one column on a phone and two from sm up", () => {
  const dl = page.match(/<dl className="([^"]*)"/);
  assert.ok(dl, "the details list changed shape");
  assert.match(dl[1], /\bgrid-cols-1\b/);
  assert.match(dl[1], /\bsm:grid-cols-\[auto_1fr\]/);
  assert.doesNotMatch(dl[1], /(^|\s)grid-cols-\[auto_1fr\]/);
});
