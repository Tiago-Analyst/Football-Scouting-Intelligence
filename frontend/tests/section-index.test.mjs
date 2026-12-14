/**
 * A link to a section that is not on the page goes nowhere, silently.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

const page = readFileSync(
  fileURLToPath(new URL("../src/app/[lang]/players/[slug]/page.tsx", import.meta.url)),
  "utf-8",
);

test("every entry in the profile's index has a section to land on", () => {
  const index = page.slice(page.indexOf("<SectionIndex"), page.indexOf("{/* Before the numbers"));
  const ids = [...index.matchAll(/\["([a-z-]+)", t\./g)].map((match) => match[1]);
  assert.equal(ids.length, 7);
  for (const id of ids) assert.ok(page.includes(`id="${id}"`), id);
});
