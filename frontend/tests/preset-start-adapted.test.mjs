/**
 * Where a named role starts, given what this load can measure.
 *
 * The weights and blocked scores below are the real ones from
 * `GET /api/v1/recruitment/presets`, 21 December 2026. Which roles are
 * disabled is not decided by a list here: it falls out of one rule, the
 * dimension with the largest weight being unavailable.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { definingScore, presetStart } from "../src/lib/weights.ts";

const read = (file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
const SCORES = [
  "ball_progression",
  "ball_security",
  "defensive_activity",
  "duel_dominance",
  "chance_creation",
  "one_v_one_threat",
  "goal_threat",
  "finishing",
];
const blocked = (...keys) => keys.map((key) => ({ key }));

const ROLES = {
  ball_playing_centre_back: [{ ball_progression: 35, ball_security: 30, duel_dominance: 20, defensive_activity: 15 }, blocked("ball_progression", "duel_dominance")],
  defensive_stopper: [{ defensive_activity: 70, duel_dominance: 30 }, blocked("duel_dominance")],
  defensive_full_back: [{ defensive_activity: 60, duel_dominance: 40 }, blocked("duel_dominance")],
  attacking_full_back: [{ chance_creation: 45, ball_progression: 30, ball_security: 10, goal_threat: 10, one_v_one_threat: 5 }, blocked("ball_progression")],
  ball_winning_midfielder: [{ defensive_activity: 50, duel_dominance: 30, ball_progression: 10, ball_security: 10 }, blocked("duel_dominance", "ball_progression")],
  deep_lying_playmaker: [{ ball_progression: 45, ball_security: 40, chance_creation: 10, goal_threat: 5 }, blocked("ball_progression")],
  box_to_box_midfielder: [{ defensive_activity: 25, ball_progression: 20, duel_dominance: 15, goal_threat: 15, ball_security: 10, chance_creation: 5, finishing: 5, one_v_one_threat: 5 }, blocked("ball_progression", "duel_dominance")],
  advanced_playmaker: [{ chance_creation: 35, ball_progression: 30, goal_threat: 20, ball_security: 10, one_v_one_threat: 5 }, blocked("ball_progression")],
  creative_winger: [{ chance_creation: 50, goal_threat: 20, ball_progression: 15, one_v_one_threat: 10, ball_security: 5 }, blocked("ball_progression")],
  direct_winger: [{ goal_threat: 40, one_v_one_threat: 25, ball_progression: 10, ball_security: 10, finishing: 10, chance_creation: 5 }, blocked("ball_progression")],
  inside_forward: [{ finishing: 45, goal_threat: 40, ball_progression: 5, chance_creation: 5, one_v_one_threat: 5 }, blocked("ball_progression")],
  poacher: [{ finishing: 70, goal_threat: 30 }, []],
  complete_forward: [{ finishing: 25, duel_dominance: 20, goal_threat: 20, ball_progression: 10, chance_creation: 10, one_v_one_threat: 10, ball_security: 5 }, blocked("duel_dominance", "ball_progression")],
  target_forward: [{ duel_dominance: 55, goal_threat: 15, finishing: 10, one_v_one_threat: 10, ball_progression: 5, chance_creation: 5 }, blocked("duel_dominance", "ball_progression")],
};
const start = (key) => presetStart({ weights: ROLES[key][0], unavailable_scores: ROLES[key][1] }, SCORES);

test("exactly the roles whose defining dimension is missing are disabled", () => {
  const disabled = Object.keys(ROLES).filter((key) => start(key).kind === "unavailable");
  assert.deepEqual(disabled.sort(), ["ball_playing_centre_back", "deep_lying_playmaker", "target_forward"]);
  // Not a coincidence: these are the three roles no player is ever assigned.
  assert.equal(start("target_forward").defining, "duel_dominance");
  assert.equal(start("deep_lying_playmaker").defining, "ball_progression");
});

test("every other role starts adapted, keeps its total and weights nothing unavailable", () => {
  for (const key of Object.keys(ROLES)) {
    const result = start(key);
    if (result.kind !== "ready") continue;
    const total = Object.values(result.weights).reduce((a, b) => a + b, 0);
    assert.equal(total, 100, `${key}: the total moved`);
    for (const { key: gone } of ROLES[key][1]) assert.equal(result.weights[gone], 0, `${key}: ${gone}`);
    assert.equal(result.adapted, ROLES[key][1].length > 0);
    assert.deepEqual(result.removed.map((r) => r.key).sort(), ROLES[key][1].map((r) => r.key).sort());
  }
});

test("a role with nothing missing is left exactly as defined", () => {
  const poacher = start("poacher");
  assert.equal(poacher.kind, "ready");
  assert.equal(poacher.adapted, false);
  assert.equal(poacher.weights.finishing, 70);
  assert.equal(poacher.weights.ball_progression, 0);
});

test("the adaptation shares weight in proportion, so the role's shape survives", () => {
  // Stopper: 70 + 30 on a missing score -> all 100 on the one score left.
  assert.equal(start("defensive_stopper").weights.defensive_activity, 100);
  // Attacking full-back: 30 freed over 45/10/10/5 (70 held).
  const afb = start("attacking_full_back").weights;
  assert.ok(afb.chance_creation > afb.ball_security && afb.ball_security >= afb.goal_threat);
});

test("the defining dimension is the largest weight, and ties go to the first listed", () => {
  assert.equal(definingScore({ a: 10, b: 30, c: 30 }), "b");
  assert.equal(definingScore({ a: 0 }), null);
});

test("both languages say it, and neither claims the role is complete", () => {
  for (const locale of ["en", "pt"]) {
    const c = JSON.parse(read(`src/i18n/dictionaries/${locale}/components.json`)).presets;
    for (const key of ["measurableAdapted", "adaptedNote", "viewOriginal", "unavailableReason"]) {
      assert.ok(c[key]?.length > 10, `${locale}: ${key}`);
    }
    assert.ok(c.measurableAdapted.includes("{pct}") && c.adaptedNote.includes("{scores}"));
    assert.ok(c.unavailableReason.includes("{score}"));
  }
  const pt = JSON.parse(read("src/i18n/dictionaries/pt/components.json")).presets;
  const en = JSON.parse(read("src/i18n/dictionaries/en/components.json")).presets;
  assert.notEqual(pt.adaptedNote, en.adaptedNote);
  assert.match(pt.measurableAdapted, /adaptada/);
});

test("an old link still means what it meant: no marker, no adapted note", () => {
  const page = read("src/app/[lang]/recruitment/page.tsx");
  assert.match(page, /first\(params\.adapted\) === "1" &&\s+blockedNow\.length === 0/);
});

test("the live brief is rebuilt when the server sends a different one", () => {
  const page = read("src/app/[lang]/recruitment/page.tsx");
  assert.match(page, /key=\{JSON\.stringify\(brief\)\}/);
});

test("players left out for lack of a requested score are counted, not hidden", () => {
  const page = read("src/app/[lang]/recruitment/page.tsx");
  assert.match(page, /results\.considered > results\.total/);
  for (const locale of ["en", "pt"]) {
    const r = JSON.parse(read(`src/i18n/dictionaries/${locale}/recruitment.json`)).results;
    assert.ok(r.notRanked.includes("{unscored}") && r.notRanked.includes("{considered}"));
  }
});

test("a role that collapses to one dimension is a search on it, not the role", () => {
  for (const key of ["defensive_stopper", "defensive_full_back"]) {
    const r = start(key);
    assert.equal(r.kind, "ready", key);
    assert.equal(r.singleDimension, true, key);
    assert.equal(r.weights.defensive_activity, 100, key);
  }
  for (const key of Object.keys(ROLES)) {
    const r = start(key);
    if (r.kind === "ready" && !["defensive_stopper", "defensive_full_back"].includes(key)) {
      assert.equal(r.singleDimension, false, `${key} keeps more than one dimension`);
    }
  }
});

test("a tie for the largest weight cannot hide a loss", () => {
  const preset = { weights: { a: 40, b: 40, c: 20 }, unavailable_scores: [{ key: "b" }] };
  const r = presetStart(preset, ["a", "b", "c"]);
  assert.equal(r.kind, "unavailable");
  assert.equal(r.reason, "defining");
  // The reason is the dimension that is missing, whichever order they come in.
  assert.equal(r.defining, "b");
  const reversed = presetStart({ weights: { b: 40, a: 40, c: 20 }, unavailable_scores: [{ key: "a" }] }, ["a", "b", "c"]);
  assert.equal(reversed.defining, "a");
});

test("losing half of the weight or more disables the role, even when its largest dimension survives", () => {
  const preset = {
    weights: { a: 40, b: 30, c: 30 },
    unavailable_scores: [{ key: "b" }, { key: "c" }],
  };
  const r = presetStart(preset, ["a", "b", "c"]);
  assert.equal(r.kind, "unavailable");
  assert.equal(r.reason, "lost-share");
  // 49% lost is adaptable; 50% is not.
  const edge = presetStart({ weights: { a: 51, b: 49 }, unavailable_scores: [{ key: "b" }] }, ["a", "b"]);
  assert.equal(edge.kind, "ready");
});

test("the adaptation mark survives only while the weights are the offered start", () => {
  const page = read("src/app/[lang]/recruitment/page.tsx");
  assert.match(page, /scoreKeys\.every\(\(key\) => \(weights\[key\] \?\? 0\) === \(offered\.weights\[key\] \?\? 0\)\)/);
});
