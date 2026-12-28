import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { it } from "node:test";
import { analyzeUrgency } from "./brief";

it("agrees on every occurrence, governing subject, denied substring and disposition", () => {
  const cases = JSON.parse(readFileSync("../backend/tests/fixtures/urgency_evidence.json", "utf8"));
  for (const [text, disposition, denied, evidence] of cases) {
    const result = analyzeUrgency(text);
    assert.equal(result.disposition, disposition, text);
    assert.deepEqual(result.denied.map(([start, end]) => text.slice(start, end)), denied, text);
    assert.deepEqual(result.evidence.map(e => [
      ...e.span, ...e.subject, e.role, e.subjectPolarity, e.reportPolarity, e.assertion, e.urgentCandidate,
    ]), evidence, text);
  }
});
