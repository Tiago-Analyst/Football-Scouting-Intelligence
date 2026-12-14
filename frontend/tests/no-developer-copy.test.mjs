/**
 * A visitor cannot check whether the backend is running, or restart an API.
 *
 * The error states used to ask them to.
 */
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

const DICTIONARIES = fileURLToPath(new URL("../src/i18n/dictionaries", import.meta.url));
// `errors.unreachable` is not rendered anywhere, so its mention of the API stays.
const INSTRUCTIONS =
  /backend is running|o backend est|restart the API|reinicie a API|Run the \w+ pipeline|Corra o (pipeline|carregador)|uvicorn|\.env\b/i;

test("no sentence gives a visitor an instruction meant for the operator", () => {
  for (const locale of ["en", "pt"]) {
    for (const file of readdirSync(`${DICTIONARIES}/${locale}`)) {
      const text = readFileSync(`${DICTIONARIES}/${locale}/${file}`, "utf-8");
      assert.equal(INSTRUCTIONS.exec(text)?.[0], undefined, `${locale}/${file}`);
    }
  }
});
