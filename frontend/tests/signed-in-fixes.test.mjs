/**
 * Three faults found by using the site signed in.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { formatDecimal } from "../src/lib/format.ts";

const read = (file) => readFileSync(fileURLToPath(new URL(`../src/${file}`, import.meta.url)), "utf-8");

test("decimals follow the reader's language", () => {
  assert.equal(formatDecimal("pt-PT", 5.15, 2), "5,15");
  assert.equal(formatDecimal("en-GB", 76, 1), "76.0");
});

test("an action redirects in the language of the page that called it", () => {
  const redirect = read("i18n/redirect.ts");
  const referer = redirect.indexOf('get("referer")');
  assert.ok(referer > 0 && referer < redirect.indexOf("get(LOCALE_COOKIE)"));
});

test("the save panel takes focus, closes on Escape and gives focus back", () => {
  const panel = read("components/shortlists/SaveToShortlist.tsx");
  assert.match(panel, /ref=\{focusOnMount\}/);
  assert.match(panel, /event\.key === "Escape"/);
  assert.match(panel, /ref=\{trigger\}/);
});
