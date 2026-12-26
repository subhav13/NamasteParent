import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";

const SOURCE = path.join(import.meta.dirname, "..");

describe("a part that is folded away", () => {
  it("is always drawn with its arrow: a line styled by hand reads as a label, not as something that opens", () => {
    const drawn = readdirSync(SOURCE, { recursive: true, encoding: "utf-8" }).filter((file) => file.endsWith(".tsx"));
    assert.ok(drawn.length > 20, "the components were found");
    const folds = drawn.filter((file) => /<(details|summary)[\s>]/.test(readFileSync(path.join(SOURCE, file), "utf-8")));
    assert.deepEqual(folds, ["components/ui/Disclosure.tsx"]);
  });
});
