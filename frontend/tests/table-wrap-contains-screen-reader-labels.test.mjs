/**
 * A table's screen-reader labels do not widen the page.
 *
 * On the shortlist detail and comparison pages the "Remover" column holds
 * `sr-only` labels. They are absolutely positioned, and without a positioned
 * ancestor they escaped the table's own scroller, so the document measured
 * 676px on a 390px screen (hiding them, or making the wrapper `relative`,
 * brought it back to 390). Whether a phone lets a reader pan to that blank
 * area was not confirmed; the cause was, so the wrapper is now the containing
 * block.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const table = readFileSync(new URL("../src/components/ui/Table.tsx", import.meta.url), "utf8");

test("the scrolling table wrapper is a positioned ancestor", () => {
  const wrap = table.match(/"scroll-shadow([^"]*)"/);
  assert.ok(wrap, "the TableWrap class list changed shape");
  assert.match(wrap[1], /\brelative\b/);
  assert.match(wrap[1], /\boverflow-x-auto\b/);
});
