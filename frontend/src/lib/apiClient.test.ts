import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError, callNowErrorMessage, createApiClient } from "./apiClient";

function client(response: () => Response, token: string | null = "token-1") {
  const calls: { url: string; init: RequestInit }[] = [];
  let unauthorized = 0;
  const api = createApiClient({
    baseUrl: "http://api.example.com/",
    getToken: async () => token,
    onUnauthorized: () => {
      unauthorized += 1;
    },
    fetchImpl: async (url, init) => {
      calls.push({ url: String(url), init: init ?? {} });
      return response();
    },
  });
  return { api, calls, unauthorizedCount: () => unauthorized };
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const rejects = (promise: Promise<unknown>, status: number, message: RegExp) =>
  assert.rejects(promise, (error: unknown) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, status);
    assert.match(error.message, message);
    return true;
  });

describe("api client", () => {
  it("sends the token only in the Authorization header", async () => {
    const { api, calls } = client(() => json({ ok: true }));
    await api.request("/api/parents", { method: "POST", body: { name: "Asha" } });
    assert.equal(calls[0].url, "http://api.example.com/api/parents");
    assert.equal((calls[0].init.headers as Record<string, string>).Authorization, "Bearer token-1");
    assert.equal(calls[0].init.body, JSON.stringify({ name: "Asha" }));
  });

  it("sends a file as it is, with its own type", async () => {
    const { api, calls } = client(() => json({ ok: true }));
    const file = new Blob(["page"], { type: "image/png" });
    await api.request("/x", { method: "POST", body: file });
    assert.equal(calls[0].init.body, file);
    assert.equal((calls[0].init.headers as Record<string, string>)["Content-Type"], "image/png");
  });

  it("handles an empty 204 response and binary downloads", async () => {
    const empty = client(() => new Response(null, { status: 204 }));
    assert.equal(await empty.api.request("/x", { method: "DELETE" }), undefined);
    const audio = client(() => new Response("abc"));
    assert.equal((await audio.api.requestBlob("/x")).size, 3);
  });

  it("signs out on 401", async () => {
    const run = client(() => json({ detail: "Invalid token" }, 401));
    await rejects(run.api.request("/x"), 401, /Invalid token/);
    assert.equal(run.unauthorizedCount(), 1);
  });

  it("treats a 401 from signing in as a wrong password, not an ended session", async () => {
    const run = client(() => json({ detail: "Wrong email or password." }, 401));
    await rejects(run.api.request("/x", { method: "POST", body: {}, anonymous: true }), 401, /Wrong email/);
    assert.equal(run.unauthorizedCount(), 0);
    assert.equal((run.calls[0].init.headers as Record<string, string>).Authorization, undefined);
  });

  it("surfaces validation and quota errors in plain words", async () => {
    const invalid = client(() => json({ detail: [{ msg: "Value error, Invalid timezone" }] }, 422));
    await rejects(invalid.api.request("/x"), 422, /^Invalid timezone$/);
    const quota = client(() => json({ detail: "Weekly limit reached." }, 429));
    await rejects(quota.api.request("/x"), 429, /Weekly limit/);
    const broken = client(() => new Response("<html>", { status: 500 }));
    await rejects(broken.api.request("/x"), 500, /error 500/);
  });

  it("explains a network failure", async () => {
    const run = client(() => {
      throw new TypeError("fetch failed");
    });
    await rejects(run.api.request("/x"), 0, /Cannot reach the server/);
  });

  it("explains why a call could not be placed", () => {
    // The server says why: agent offline, calls stopped or sign-in unavailable.
    assert.equal(callNowErrorMessage(new ApiError("Calls are stopped.", 503)), "Calls are stopped.");
    assert.match(callNowErrorMessage(new ApiError("x", 409)), /already on a call/);
    assert.match(callNowErrorMessage(new ApiError("x", 403)), /no extra calls left/);
    assert.equal(callNowErrorMessage(new ApiError("Other", 500)), "Other");
  });
});
