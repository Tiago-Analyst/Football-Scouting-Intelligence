/**
 * The Data Quality loading state does not let the footer shift.
 *
 * The report that replaces the skeleton is far taller than the skeleton, so a
 * short one left the footer inside the viewport and the report then pushed it
 * out: a layout shift of 0.312 on desktop and 0.435 on mobile, attributed to
 * the footer, whenever the data arrived after the first paint (reproduced with
 * Fast 4G throttling, five runs out of five). The skeleton now reserves the
 * height of the screen. No millisecond figures are asserted here: only that the
 * space is reserved and that nothing is hidden or faked to get there.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const loading = readFileSync(
  new URL("../src/app/[lang]/data-quality/loading.tsx", import.meta.url),
  "utf8",
);
const code = loading.replace(/\/\*[\s\S]*?\*\//g, "");

test("the skeleton reserves the height of the screen", () => {
  assert.match(code, /className="min-h-svh /);
});

test("it reserves space only: no fake values, no cached or static data", () => {
  assert.doesNotMatch(code, /getDataQuality|apiFetch|revalidate/);
  assert.doesNotMatch(code, /\d{2,}\s*(%|of)/);
});
