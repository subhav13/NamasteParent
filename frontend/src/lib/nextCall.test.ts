import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { nextCall, type CallContext, type CallPlan } from "./nextCall";

// Written by the server's own code: scripts/build_next_call_cases.py.
const shared = JSON.parse(
  readFileSync(path.join(import.meta.dirname, "../../../backend/tests/fixtures/next_call.json"), "utf8"),
) as { timeZone: string; cases: { name: string; at: string; parent: CallContext; plan: CallPlan }[] };

describe("the browser plans the next call as the server does", () => {
  it("has a case for each rule", () => assert.ok(shared.cases.length >= 40));
  for (const { name, at, parent, plan } of shared.cases) {
    it(name, () => assert.deepEqual(nextCall(parent, new Date(at), shared.timeZone), plan));
  }
});
