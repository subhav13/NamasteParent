import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";
import { CALL_LANGUAGES, READING_LANGUAGES, languageLabel, languageName } from "./languages";

describe("languages", () => {
  it("lists the same languages as the backend, in the same order", () => {
    // npm test runs in frontend/.
    const source = readFileSync(join(process.cwd(), "../backend/app/languages.py"), "utf8");
    const backend = [...source.matchAll(/Language\("([a-z]{2}-IN)", "([^"]+)", "([^"]+)"\)/g)].map(
      ([, code, name, native]) => ({ code, name, native }),
    );
    assert.equal(backend.length, 11);
    assert.deepEqual(READING_LANGUAGES, backend);
    assert.deepEqual(CALL_LANGUAGES, backend.filter(({ code }) => code !== "en-IN"));
  });

  it("names a language in English and in its own script", () => {
    assert.equal(languageName("ta-IN"), "Tamil");
    assert.equal(languageLabel(CALL_LANGUAGES[2]), "Tamil · தமிழ்");
    assert.equal(languageLabel(READING_LANGUAGES.at(-1)!), "English");
  });
});
