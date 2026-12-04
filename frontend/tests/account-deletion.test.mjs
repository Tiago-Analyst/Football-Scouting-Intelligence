/**
 * Erasing an account cannot be undone, so the control that does it is pinned.
 *
 * The backend requires the password and answers a wrong one like a failed
 * sign-in. The interface has to ask for it, send it to the right place with the
 * visitor's own session, and leave nothing signed in afterwards.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
const action = read("src/app/actions/auth.ts");
const account = read("src/app/[lang]/account/page.tsx");

/** The body of one exported server action. */
function bodyOf(name) {
  const start = action.indexOf(`export async function ${name}`);
  assert.ok(start >= 0, `${name} is missing`);
  const next = action.indexOf("\nexport async function", start + 1);
  return action.slice(start, next < 0 ? undefined : next);
}

test("the action deletes /auth/me with the password and the visitor's own session", () => {
  const body = bodyOf("deleteAccountAction");
  assert.match(body, /"\/api\/v1\/auth\/me"/);
  assert.match(body, /method: "DELETE"/);
  assert.match(body, /body: \{ password \}/);
  assert.match(body, /cookie/);
});

test("it refuses an empty password before calling the API, and clears the session after", () => {
  const body = bodyOf("deleteAccountAction");
  assert.ok(body.indexOf("auth_missing_delete") < body.indexOf("apiFetchWithHeaders"));
  assert.ok(body.indexOf("apiFetchWithHeaders") < body.indexOf("clearSession()"));
  assert.match(body, /sign-in\?deleted=1/);
});

test("the account page asks for the password in a destructive form", () => {
  assert.match(account, /action=\{deleteAccountAction\}/);
  assert.match(account, /destructive/);
  assert.match(account, /name="password"/);
});

test("every sentence it can show exists in both languages", () => {
  for (const locale of ["en", "pt"]) {
    const auth = JSON.parse(read(`src/i18n/dictionaries/${locale}/auth.json`));
    for (const key of [
      "deleteTitle",
      "deleteDescription",
      "deleteBody",
      "deletePassword",
      "deleteSubmit",
    ]) {
      assert.ok(auth.account[key], `${locale} account.${key}`);
    }
    assert.ok(auth.errors.auth_missing_delete, `${locale} errors.auth_missing_delete`);
    assert.ok(auth.signIn.accountDeleted, `${locale} signIn.accountDeleted`);
  }
});
