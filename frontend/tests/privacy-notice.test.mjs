/**
 * The privacy notice names cookies, lifetimes and stored values. Each of those
 * is a fact about code, so each is checked against the code.
 *
 * The failure this guards against is quiet: a cookie is renamed, a lifetime
 * changes, a new thing is stored, and a page that tells people what is kept
 * goes on saying the old thing.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
const copy = (locale) =>
  JSON.stringify(JSON.parse(read(`src/i18n/dictionaries/${locale}/privacy.json`)));

test("the cookie and storage names in the notice are the ones the code sets", () => {
  const names = {
    fri_session: /SESSION_COOKIE = "fri_session"/.test(read("src/lib/auth.ts")),
    fri_user: /IDENTITY_COOKIE = "fri_user"/.test(read("src/lib/session-identity.ts")),
    "fri-locale": /LOCALE_COOKIE = "fri-locale"/.test(read("src/i18n/config.ts")),
    "fri-theme": /THEME_STORAGE_KEY = "fri-theme"/.test(
      read("src/components/shell/ThemeScript.tsx"),
    ),
  };
  for (const [name, defined] of Object.entries(names)) {
    assert.ok(defined, `${name} is no longer defined under that name`);
    for (const locale of ["en", "pt"]) {
      assert.ok(copy(locale).includes(name), `${locale} notice does not mention ${name}`);
    }
  }
});

test("the stated lifetimes match the code", () => {
  // Fourteen days for the session, a year for the language.
  assert.match(read("src/lib/auth.ts"), /SESSION_MAX_AGE = 60 \* 60 \* 24 \* 14/);
  assert.match(read("src/i18n/config.ts"), /LOCALE_COOKIE_MAX_AGE = 60 \* 60 \* 24 \* 365/);
  assert.ok(copy("en").includes("fourteen days") && copy("en").includes("a year"));
  assert.ok(copy("pt").includes("catorze dias") && copy("pt").includes("um ano"));
});

test("both languages have the same sections, and the page is linked from the footer", () => {
  const en = JSON.parse(read("src/i18n/dictionaries/en/privacy.json"));
  const pt = JSON.parse(read("src/i18n/dictionaries/pt/privacy.json"));
  assert.equal(en.sections.length, pt.sections.length);
  en.sections.forEach((s, i) =>
    assert.equal(s.paragraphs.length, pt.sections[i].paragraphs.length),
  );
  assert.match(read("src/lib/nav.ts"), /href: "\/privacy"/);
});

test("it says no account deletion button exists only while that is true", () => {
  // When a delete control is added, the sentence promising "ask and it will be
  // done" is out of date and this test is the reminder to rewrite it.
  const hasControl =
    /method: "DELETE"[\s\S]{0,200}auth\/me|auth\/me[\s\S]{0,200}method: "DELETE"/.test(
      read("src/app/actions/auth.ts"),
    );
  const says = copy("en").includes("no delete button");
  assert.equal(says, !hasControl, "the notice and the interface disagree about account deletion");
});
