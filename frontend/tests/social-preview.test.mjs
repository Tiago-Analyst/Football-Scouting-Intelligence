/**
 * What a shared link shows.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

const read = (file) => readFileSync(fileURLToPath(new URL(`../src/${file}`, import.meta.url)), "utf-8");

test("a player's card is drawn when it is asked for, never at build time", () => {
  const card = read("app/[lang]/players/[slug]/opengraph-image.tsx");
  assert.match(card, /generateStaticParams\(\) \{\s*return \[\];/);
});

test("a card carries a name and no measurement", () => {
  const card = read("app/[lang]/players/[slug]/opengraph-image.tsx");
  assert.equal(/profile\.(stats|roles|similar)|market_value|percentile/.test(card), false);
});

test("link preview agents may read a player, search engines may not", () => {
  const robots = read("app/robots.ts");
  assert.match(robots, /userAgent: "\*", allow: "\/", disallow/);
  assert.match(robots, /userAgent: LINK_PREVIEW_AGENTS/);
  assert.equal(/Googlebot|Bingbot/.test(robots), false);
});
