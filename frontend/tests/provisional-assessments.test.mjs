/**
 * Provisional assessments: one marker, on every list that shows a player.
 *
 * Minutes played and minutes described in detail are different facts. On the
 * 21 Dec 2026 snapshot, 20% of rows with 450+ minutes played had detailed
 * coverage under 90%, and a player can have 1,175 minutes played and 400
 * recorded. The band is decided by the server from minutes played; this adds
 * only the second case, and reuses the same badge so lists gain no new label.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { PROVISIONAL_MINUTES, detailReduced } from "../src/lib/sample.ts";

const read = (file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");

test("450 minutes is the presentation threshold", () => {
  assert.equal(PROVISIONAL_MINUTES, 450);
});

test("detail is reduced only when played is enough and recorded is not", () => {
  assert.equal(detailReduced(1175, 400), true);
  assert.equal(detailReduced(1175, 450), false);
  // A short sample is the band's job, not this one's.
  assert.equal(detailReduced(300, 200), false);
});

test("silence from the provider is not read as nought", () => {
  assert.equal(detailReduced(1175, null), false);
  assert.equal(detailReduced(1175, undefined), false);
  assert.equal(detailReduced(null, 100), false);
});

test("every list that shows a player passes the recorded minutes to the badge", () => {
  for (const file of [
    "src/app/[lang]/players/(search)/page.tsx",
    "src/app/[lang]/players/[slug]/page.tsx",
    "src/app/[lang]/similar/page.tsx",
    "src/app/[lang]/recruitment/page.tsx",
    "src/app/[lang]/replacements/page.tsx",
    "src/app/[lang]/opportunities/page.tsx",
    "src/components/shortlists/ComparisonTable.tsx",
  ]) {
    assert.match(read(file), /recordedMinutes=\{/, file);
  }
});

test("the badge is not drawn for a consolidated sample with full detail", () => {
  assert.match(read("src/components/ui/SampleSizeBadgeView.tsx"), /band === "established" && !copy\.detail/);
});

test("both languages explain it with both numbers", () => {
  for (const locale of ["en", "pt"]) {
    const g = JSON.parse(read(`src/i18n/dictionaries/${locale}/glossary.json`));
    assert.ok(g.detailReduced.length > 4);
    assert.ok(g.detailReducedExplanation.includes("{minutes}") && g.detailReducedExplanation.includes("{recorded}"));
  }
});

test("unknown, zero and inconsistent recorded minutes", () => {
  // Unknown (the provider said nothing): never a flag.
  assert.equal(detailReduced(900, null), false);
  // Zero recorded with minutes played: the provider described none of it.
  assert.equal(detailReduced(900, 0), true);
  // Recorded above played (17% of rows): more detail than football, not less.
  assert.equal(detailReduced(900, 1000), false);
  // The edges of the threshold.
  assert.equal(detailReduced(450, 449), true);
  assert.equal(detailReduced(450, 450), false);
  assert.equal(detailReduced(449, 0), false);
});

test("shortlist rows resolve the limited-detail copy per player", () => {
  const page = read("src/app/[lang]/shortlists/[id]/page.tsx");
  assert.match(page, /detailReduced\(player\.minutes, player\.recorded_minutes\)/);
  assert.match(page, /\`detail:\$\{player\.player_id\}\`/);
  const row = read("src/components/shortlists/EntryRow.tsx");
  assert.match(row, /sampleCopy\[\`detail:\$\{player\.player_id\}\`\] \?\? sampleCopy\[player\.sample_band\]/);
});

test("the recruitment row keeps its explanation, since the numbers are the point", () => {
  const page = read("src/app/[lang]/recruitment/page.tsx");
  const block = page.slice(page.indexOf("<SampleSizeBadge"), page.indexOf("<SampleSizeBadge") + 400);
  assert.ok(!block.includes("showTooltip={false}"));
});
