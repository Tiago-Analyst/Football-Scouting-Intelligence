/**
 * Every page either names its own address or asks not to be indexed.
 *
 * The layout once declared the canonical URL, so every page on the site told
 * search engines it was the home page.
 */
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const APP = fileURLToPath(new URL("../src/app/[lang]", import.meta.url));
const pages = readdirSync(APP, { recursive: true })
  .map(String)
  .filter((file) => path.basename(file) === "page.tsx")
  // The catch-all only calls notFound(), and Next marks a 404 noindex itself.
  .filter((file) => !file.includes("[...unmatched]"));

const PATHS = {
  "page.tsx": "/",
  "players/(search)/page.tsx": "/players",
  "players/[slug]/page.tsx": "/players/${slug}",
};

test("each page names its own path, or is noindex", () => {
  assert.ok(pages.length > 20);
  for (const file of pages) {
    const source = readFileSync(path.join(APP, file), "utf-8");
    const route = file.split(path.sep).join("/");
    if (/robots: NOINDEX/.test(source)) continue;
    const expected = PATHS[route] ?? `/${path.posix.dirname(route)}`;
    const declared = source.match(/pageMetadata\(\s*["`]([^"`]*)["`]/)?.[1];
    assert.equal(declared, expected, route);
  }
});
