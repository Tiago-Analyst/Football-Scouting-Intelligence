/**
 * What the emailed-link pages must not do.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (file) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");
const forms = read("components/auth/EmailLinkForms.tsx");

test("the token is read from the fragment, which no server receives", () => {
  assert.match(forms, /location\.hash/);
  assert.equal(/location\.search|useSearchParams/.test(forms), false);
});

test("opening a link spends nothing: only a form does", () => {
  // The one thing run on load is the check, which consumes nothing.
  const effect = forms.slice(forms.indexOf("useEffect(() =>"), forms.indexOf("}, [token]);"));
  assert.match(effect, /checkRegistrationLinkAction/);
  assert.equal(/completeRegistrationAction|confirmVerificationAction/.test(effect), false);
});

test("an address is asked for alone, with no password beside it", () => {
  const page = read("app/[lang]/register/page.tsx");
  assert.match(page, /startRegistrationAction/);
  assert.equal(page.includes("PasswordField"), false);
});

test("no email setting reaches the browser", () => {
  const example = readFileSync(new URL("../.env.local.example", import.meta.url), "utf8");
  assert.equal(/RESEND|EMAIL_FROM/.test(example + forms), false);
});
