import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createSession, type TokenStorage } from "./session";

function fakeStorage(): TokenStorage & { values: Map<string, string> } {
  const values = new Map<string, string>();
  return {
    values,
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => void values.set(key, value),
    removeItem: (key) => void values.delete(key),
  };
}

describe("session", () => {
  it("keeps the token across reloads and forgets it on sign-out", () => {
    const storage = fakeStorage();
    createSession(() => storage).set("token-1");
    const reloaded = createSession(() => storage);
    assert.equal(reloaded.get(), "token-1");
    reloaded.clear();
    assert.equal(reloaded.get(), null);
    assert.equal(storage.values.size, 0);
  });

  it("tells subscribers about changes, including another tab's", () => {
    const session = createSession(fakeStorage);
    let changes = 0;
    const stop = session.subscribe(() => {
      changes += 1;
    });
    session.set("token-1");
    session.clear();
    session.changedElsewhere("namasteparent.token");
    session.changedElsewhere(null);
    session.changedElsewhere("something-else");
    assert.equal(changes, 4);
    stop();
    session.set("token-2");
    assert.equal(changes, 4);
  });

  it("stays signed in for the visit when the browser will not store the token", () => {
    const full = fakeStorage();
    full.setItem = () => {
      throw new Error("QuotaExceededError");
    };
    for (const storage of [full, null]) {
      const session = createSession(() => storage);
      session.set("token-1");
      assert.equal(session.get(), "token-1");
      session.clear();
      assert.equal(session.get(), null);
    }
  });
});
