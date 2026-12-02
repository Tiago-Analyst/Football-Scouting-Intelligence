/**
 * A player whose position group is an estimate says so, in both languages,
 * wherever the group is read.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { dictionary } from "./helpers/dictionaries.mjs";

const read = (file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
const component = read("src/components/player/InferredGroup.tsx");
const profile = read("src/app/[lang]/players/[slug]/page.tsx");
const search = read("src/app/[lang]/players/(search)/page.tsx");
const types = read("src/types/api.ts");

test("nothing is drawn for a group a source gave", () => {
  const guards = component.match(/if \(!player\.position_group_inferred\) return null;/g) ?? [];
  assert.equal(guards.length, 2, "the badge and the note both start by checking the flag");
});

test("the profile and the search list both mark an estimate", () => {
  assert.match(profile, /<InferredGroupBadge t=\{t\} player=\{player\} \/>/);
  assert.match(profile, /<InferredGroupNote t=\{t\} player=\{player\} \/>/);
  assert.match(search, /<InferredGroupBadge t=\{t\} player=\{player\} \/>/);
});

test("the note is said before the percentiles, not after", () => {
  assert.ok(profile.indexOf("<InferredGroupNote") < profile.indexOf("<StatTile"));
});

test("the API fields are optional, so an older response still types", () => {
  assert.match(types, /position_group_inferred\?: boolean;/);
  assert.match(types, /position_inference_confidence\?: number \| null;/);
});

test("both languages carry every key, with the same placeholders", () => {
  const placeholders = (text) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
  const en = dictionary("en", "components").inferredGroup;
  const pt = dictionary("pt", "components").inferredGroup;
  for (const key of ["badge", "badgeHint", "noteTitle", "note"]) {
    assert.ok(en[key] && pt[key], key);
    assert.deepEqual(placeholders(pt[key]), placeholders(en[key]), key);
  }
  assert.deepEqual(placeholders(en.note), ["confidence", "group", "groupPlural", "label"]);
});

test("the two generic provider labels are named, so Portuguese does not print English", () => {
  const pt = dictionary("pt", "glossary").providerPositions;
  assert.equal(pt.Defender, "Defesa");
  assert.equal(pt.Forward, "Avançado");
  const en = dictionary("en", "glossary").providerPositions;
  assert.equal(en.Defender, "Defender");
  assert.equal(en.Forward, "Forward");
});

test("the Portuguese says the estimate can be wrong and that the player is not counted", () => {
  const { note } = dictionary("pt", "components").inferredGroup;
  assert.match(note, /pode estar errada/);
  assert.match(note, /não conta entre eles/);
});
