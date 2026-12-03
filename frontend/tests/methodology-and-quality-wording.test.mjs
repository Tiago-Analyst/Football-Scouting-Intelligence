/**
 * Methodology and Data Quality say what the code and the data do.
 *
 * Found by the 3 December v2 audit: Methodology claimed one universal
 * playing-minutes denominator for every per-90 (the registry has two), Data
 * Quality printed a measurement from 8 October as "the snapshot this was last
 * audited against", and the Portuguese sample bands used older words than the
 * rest of the product.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
const dict = (lang, file) => JSON.parse(read(`src/i18n/dictionaries/${lang}/${file}.json`));

test("Methodology does not claim one universal per-90 denominator", () => {
  const en = dict("en", "methodology").per90.body;
  const pt = dict("pt", "methodology").per90.body;
  assert.doesNotMatch(en, /divided by actual minutes played/i);
  assert.doesNotMatch(pt, /minutos efetivamente jogados/i);
  assert.match(en, /no single denominator/i);
  assert.match(pt, /Não existe um único denominador/);
  // Both families are named, in both languages.
  assert.match(en, /goals, assists and goals conceded divide by minutes played/i);
  assert.match(en, /detailed feed[\s\S]*minutes that feed recorded/i);
  assert.match(pt, /Golos, assistências e golos sofridos dividem pelos minutos jogados/);
  assert.match(pt, /feed detalhado[\s\S]*minutos que esse feed registou/);
  // Percentage metrics are still explained as ratios, not rates.
  assert.match(en, /Percentage metrics[\s\S]*ratios of attempts/);
  assert.match(pt, /As métricas percentuais[\s\S]*rácios de tentativas/);
});

test("the families it names are the ones the denominator registry holds", () => {
  const py = read("../backend/app/analytics/denominators.py");
  const confirmed = py.slice(py.indexOf("CONFIRMED:"), py.indexOf("INFERRED:"));
  for (const metric of ["goals_per90", "assists_per90", "goals_conceded_per90"]) {
    assert.match(confirmed, new RegExp(`"${metric}": Denominator\.PLAYING`));
  }
  for (const metric of ["shots_per90", "passes_per90", "tackles_per90", "interceptions_per90"]) {
    assert.match(confirmed, new RegExp(`"${metric}": Denominator\.RECORDED`));
  }
});

test("Methodology names the sample bands the way the rest of the product does", () => {
  for (const lang of ["en", "pt"]) {
    const bands = dict(lang, "glossary").sampleBands;
    const sample = dict(lang, "methodology").sample;
    for (const [band, key] of [
      ["very_low", "veryLowRest"],
      ["low", "lowRest"],
      ["developing", "developingRest"],
      ["established", "establishedRest"],
    ]) {
      assert.ok(
        sample[key].startsWith(` — ${bands[band].toLowerCase()}`),
        `${lang}: ${key} does not start with "${bands[band]}"`,
      );
    }
  }
  assert.doesNotMatch(JSON.stringify(dict("pt", "methodology").sample), /amostra (muito )?baixa/);
});

test("the Portuguese role sentence agrees with its subject", () => {
  const best = dict("pt", "methodology").roles.best;
  assert.match(best, /função com pontuação mais alta é apresentada como/);
  assert.doesNotMatch(best, /é apresentado como/);
});

test("Data Quality keeps the old measurement dated and reads today's composition live", () => {
  for (const lang of ["en", "pt"]) {
    const limits = dict(lang, "quality").limits;
    // The measurement says it is historical and names the snapshot.
    assert.match(limits.maturityMeasured, lang === "en" ? /^Historical validation/ : /^Validação histórica/);
    assert.match(limits.maturityMeasured, lang === "en" ? /8 October 2026/ : /8 de outubro de 2026/);
    assert.doesNotMatch(limits.maturityMeasured, /last audited|audited pela última/i);
    // The composition now is a template, never a written-down count.
    for (const key of ["maturityNowBefore", "maturityNowAfter"]) {
      assert.ok(limits[key], `${lang}: ${key} missing`);
      // 900 is the threshold the sentence defines, not a count of anything.
      assert.doesNotMatch(limits[key].replace(/900/g, ""), /\d/, `${lang}: ${key} has a count written in`);
    }
    assert.ok(limits.maturityNowBefore.includes("{established}") && limits.maturityNowBefore.includes("{total}"));
    assert.ok(limits.maturityNowAfter.includes("{early}"));
  }
  const page = read("src/app/[lang]/data-quality/page.tsx");
  assert.match(page, /seasonSpread\(competitions\)/);
  assert.match(page, /\{spread \? \(/);
});

test("900 minutes is not called a full season in the methodology documents", () => {
  const doc = read("../docs/methodology.md");
  assert.doesNotMatch(doc, /reached a full season/);
  assert.doesNotMatch(doc, /With a full season/);
});
