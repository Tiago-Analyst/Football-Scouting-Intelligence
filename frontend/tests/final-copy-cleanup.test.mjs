import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const dict = (lang, file) =>
  JSON.parse(readFileSync(new URL(`../src/i18n/dictionaries/${lang}/${file}.json`, import.meta.url), "utf8"));
const src = (path) => readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");

test("900 minutes is called an established sample, never a full season", () => {
  for (const lang of ["en", "pt"]) {
    const bad = lang === "en" ? /full[- ]season|of a season/i : /época (completa|inteira)|de uma época/i;
    const spots = [
      dict(lang, "glossary").sampleExplanations.established,
      dict(lang, "players").table.rankedEvidence,
      dict(lang, "similarity").table.seasonShare,
      dict(lang, "replacements").table.seasonShare,
      dict(lang, "messages").ranking_shrunk,
      dict(lang, "components").comparisonPopulation?.maturityNote ?? "",
    ];
    for (const text of spots) assert.doesNotMatch(String(text), bad, `${lang}: ${text}`);
  }
  assert.match(src("lib/sample.ts"), /Established sample: at least 900 minutes/);
});

test("the sample thresholds are unchanged", () => {
  const py = readFileSync(new URL("../../backend/app/analytics/sample.py", import.meta.url), "utf8");
  assert.match(py, /LOW_SAMPLE_MINUTES = 180/);
  assert.match(py, /DEVELOPING_SAMPLE_MINUTES = 450/);
  assert.match(py, /ESTABLISHED_SAMPLE_MINUTES = 900/);
});

test("Data Quality names canonical metrics in the reader's language; formulas keep identifiers", () => {
  const page = src("app/[lang]/data-quality/page.tsx");
  assert.match(page, /metricName\(t, metric\.metric\)/);
  assert.match(page, /= \{metric\.formula\}/);
  const pt = dict("pt", "glossary").canonicalMetrics;
  assert.equal(pt.aerial_duels, "Duelos aéreos");
  assert.equal(pt.progressive_passes, "Passes progressivos");
  assert.equal(pt.non_penalty_goals, "Golos sem penáltis");
});

test("a role's score component is named through the glossary, not left in English", () => {
  const names = src("i18n/metricNames.ts");
  assert.match(names, /replace\(\/\^score:\//);
  assert.match(src("app/[lang]/players/[slug]/page.tsx"), /componentName\(t, component\.metric/);
  assert.equal(dict("pt", "glossary").scores.ball_security.label, "Segurança de bola");
});

test("the sample explanation is rendered once on a profile", () => {
  const page = src("app/[lang]/players/[slug]/page.tsx");
  assert.doesNotMatch(page, /sampleExplanations/);
  assert.match(src("components/player/DataConfidence.tsx"), /sampleExplanations\[sample\.band\]/);
});

test("inference confidence names the model, in both languages", () => {
  for (const lang of ["en", "pt"]) {
    const g = dict(lang, "components").inferredGroup;
    const re = lang === "en" ? /model confidence: \{confidence\}%/ : /confiança do modelo: \{confidence\}%/;
    assert.match(g.badgeHint, re);
    assert.match(g.note, re);
  }
});

test("search copy says percentiles are calculated within the group, not that rows are sorted", () => {
  const pt = dict("pt", "players");
  assert.doesNotMatch(pt.description, /ordenado/);
  assert.match(pt.description, /calculados face ao respetivo grupo posicional/);
  assert.match(dict("en", "players").description, /calculated within/);
});

test("1v1 Threat is labelled as attacking, in both languages", () => {
  assert.equal(dict("en", "glossary").scores.one_v_one_threat.label, "Attacking 1v1 Threat");
  assert.equal(dict("pt", "glossary").scores.one_v_one_threat.label, "Ameaça ofensiva no 1x1");
});
