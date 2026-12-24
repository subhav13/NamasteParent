import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { googleSignInEnabled } from "./signInOptions";

describe("sign-in options", () => {
  it("offers Google only when switched on", () => {
    assert.equal(googleSignInEnabled(undefined), false);
    assert.equal(googleSignInEnabled("false"), false);
    assert.equal(googleSignInEnabled("true"), true);
  });
});
